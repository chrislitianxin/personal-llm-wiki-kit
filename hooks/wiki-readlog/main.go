// wiki-readlog is a Claude Code PostToolUse hook for Read, Grep, Glob and Bash.
// It appends one JSON line per wiki path a tool call touched to
// $WIKI_ROOT/state/reads.jsonl. It logs paths only, never file contents or tool output.
// It always exits 0: a hook failure must never block a tool call.
//
// Hooks do not inherit your shell environment, so bake settings in at build time:
//
//	go build -trimpath -ldflags="-s -w -X main.defaultRoot=$WIKI_ROOT" -o wiki-readlog .
//
// Optional -X values: main.nightlyTask (default "wiki-nightly"),
// main.reviewMarker (a regexp matched against the transcript head; matching
// sessions get kind "pr-review"). The env vars WIKI_ROOT, WIKI_READS_LOG,
// WIKI_NIGHTLY_TASK and WIKI_REVIEW_MARKER override them when set.
package main

import (
	"bytes"
	"encoding/json"
	"io"
	"os"
	"path/filepath"
	"regexp"
	"runtime"
	"sort"
	"strings"
	"sync"
	"time"
)

var (
	defaultRoot  = ""
	nightlyTask  = "wiki-nightly"
	reviewMarker = ""
)

const (
	maxInput   = 4 << 20
	maxCommand = maxInput
	maxTokens  = 4000
	maxPaths   = 200
	maxPathLen = 300
)

var (
	taskRe      *regexp.Regexp
	compileOnce sync.Once
)

func compile() {
	taskRe = regexp.MustCompile(`scheduled-task name=\\"([A-Za-z0-9_-]+)`)
}

type hookInput struct {
	SessionID      string          `json:"session_id"`
	TranscriptPath string          `json:"transcript_path"`
	Cwd            string          `json:"cwd"`
	ToolName       string          `json:"tool_name"`
	AgentID        string          `json:"agent_id"`
	ToolInput      json.RawMessage `json:"tool_input"`
}

type toolInput struct {
	FilePath string `json:"file_path"`
	Path     string `json:"path"`
	Pattern  string `json:"pattern"`
	Command  string `json:"command"`
}

type record struct {
	Ts        string `json:"ts"`
	SessionID string `json:"session_id"`
	Cwd       string `json:"cwd"`
	Tool      string `json:"tool"`
	Path      string `json:"path"`
	Kind      string `json:"kind"`
	Task      string `json:"task,omitempty"`
	Agent     string `json:"agent,omitempty"`
	Write     bool   `json:"w,omitempty"`
}

// access is one logged path; a call that reads and writes a path yields two.
type access struct {
	path  string
	write bool
}

func main() {
	defer func() { recover(); os.Exit(0) }()
	run()
}

func env(key, def string) string {
	if v := os.Getenv(key); v != "" {
		return v
	}
	return def
}

func run() {
	root := filepath.Clean(env("WIKI_ROOT", defaultRoot))
	if root == "." || root == "/" || !filepath.IsAbs(root) {
		return
	}
	raw, err := io.ReadAll(io.LimitReader(os.Stdin, maxInput))
	if err != nil || !bytes.Contains(bytes.ToLower(raw), []byte(strings.ToLower(filepath.Base(root)))) {
		return
	}
	if st, err := os.Stat(root); err != nil || !st.IsDir() {
		return
	}
	var in hookInput
	if json.Unmarshal(raw, &in) != nil {
		return
	}
	var ti toolInput
	_ = json.Unmarshal(in.ToolInput, &ti)

	home, _ := os.UserHomeDir()
	r := resolver{root: root, cwd: in.Cwd, home: home, fold: runtime.GOOS == "darwin" || runtime.GOOS == "windows"}
	acc := r.collect(in.ToolName, ti)
	if len(acc) == 0 {
		return
	}
	kind, task := classify(in.TranscriptPath)
	ts := time.Now().UTC().Format(time.RFC3339)

	var buf bytes.Buffer
	enc := json.NewEncoder(&buf)
	enc.SetEscapeHTML(false)
	for _, a := range acc {
		_ = enc.Encode(record{
			Ts: ts, SessionID: in.SessionID, Cwd: in.Cwd, Tool: in.ToolName, Path: a.path,
			Kind: kind, Task: task, Agent: in.AgentID, Write: a.write,
		})
	}
	logPath := env("WIKI_READS_LOG", filepath.Join(root, "state", "reads.jsonl"))
	if err := os.MkdirAll(filepath.Dir(logPath), 0o755); err != nil {
		return
	}
	f, err := os.OpenFile(logPath, os.O_APPEND|os.O_CREATE|os.O_WRONLY, 0o644)
	if err != nil {
		return
	}
	// One write call per hook keeps concurrent sessions' lines from interleaving.
	_, _ = f.Write(buf.Bytes())
	_ = f.Close()
}

type resolver struct {
	root, cwd, home string
	fold            bool
	seen            map[access]bool
	out             []access
}

func exists(p string) bool {
	_, err := os.Stat(p)
	return err == nil
}

// rel maps a word to a wiki-relative path, or "" when it is outside the wiki or
// not a real path. A read must exist on disk. A write must have an existing
// parent directory. Words with unexpanded variables or command substitution are
// skipped, so free text and "$OUT/x" are never taken for paths.
func (r *resolver) rel(tok string, write bool) string {
	if tok == "" || len(tok) > 4096 {
		return ""
	}
	if i := strings.LastIndexByte(tok, '='); i >= 0 && strings.HasPrefix(tok, "-") {
		tok = tok[i+1:]
	}
	switch {
	case tok == "~" || strings.HasPrefix(tok, "~/"):
		if r.home == "" {
			return ""
		}
		tok = r.home + tok[1:]
	case strings.HasPrefix(tok, "$HOME/"):
		if r.home == "" {
			return ""
		}
		tok = r.home + tok[5:]
	}
	if strings.ContainsAny(tok, "$`\n") {
		return ""
	}
	abs := tok
	if !filepath.IsAbs(abs) {
		if r.cwd == "" || !filepath.IsAbs(r.cwd) {
			return ""
		}
		abs = filepath.Join(r.cwd, tok)
	}
	abs = filepath.Clean(abs)
	p, ok := r.under(abs)
	if !ok {
		return ""
	}
	if write {
		if !exists(filepath.Dir(abs)) {
			return ""
		}
	} else if !exists(abs) {
		return ""
	}
	return p
}

// under reports whether abs is the wiki root or inside it. Comparison folds case
// on case-insensitive filesystems (macOS, Windows defaults).
func (r *resolver) under(abs string) (string, bool) {
	sep := string(filepath.Separator)
	eq := func(a, b string) bool {
		if r.fold {
			return strings.EqualFold(a, b)
		}
		return a == b
	}
	if eq(abs, r.root) {
		return ".", true
	}
	if len(abs) <= len(r.root)+1 || !eq(abs[:len(r.root)], r.root) || abs[len(r.root):len(r.root)+1] != sep {
		return "", false
	}
	p := abs[len(r.root)+1:]
	if len(p) > maxPathLen {
		return "", false
	}
	return p, true
}

// chdir follows a cd inside the command. A target it cannot resolve (a variable,
// a command substitution) clears cwd, so later relative words are ignored.
func (r *resolver) chdir(dir string) {
	switch {
	case dir == "-" || strings.ContainsAny(dir, "$`*?"):
		r.cwd = ""
		return
	case dir == "~" || strings.HasPrefix(dir, "~/"):
		if r.home == "" {
			r.cwd = ""
			return
		}
		dir = r.home + dir[1:]
	}
	if !filepath.IsAbs(dir) {
		if r.cwd == "" {
			return
		}
		dir = filepath.Join(r.cwd, dir)
	}
	r.cwd = filepath.Clean(dir)
}

func (r *resolver) add(p string, write bool) {
	a := access{p, write}
	if p == "" || r.seen[a] || len(r.out) >= maxPaths {
		return
	}
	r.seen[a] = true
	r.out = append(r.out, a)
}

func (r *resolver) collect(tool string, ti toolInput) []access {
	r.seen = map[access]bool{}
	switch tool {
	case "Read":
		r.add(r.rel(ti.FilePath, false), false)
	case "Grep":
		p := ti.Path
		if p == "" {
			p = "."
		}
		r.add(r.rel(p, false), false)
	case "Glob":
		base := ti.Path
		if base == "" {
			base = "."
		}
		if !filepath.IsAbs(ti.Pattern) {
			base = filepath.Join(base, staticPrefix(ti.Pattern))
		} else {
			base = staticPrefix(ti.Pattern)
		}
		r.add(r.rel(base, false), false)
	case "Bash":
		cmd := ti.Command
		if len(cmd) > maxCommand {
			cmd = cmd[:maxCommand]
		}
		for _, sc := range parse(cmd) {
			if sc.cd != nil {
				r.chdir(*sc.cd)
				continue
			}
			for _, t := range sc.args {
				if strings.ContainsAny(t, "*?[") {
					t = staticPrefix(t)
				}
				r.add(r.rel(t, false), false)
			}
			for _, t := range sc.writes {
				r.add(r.rel(t, true), true)
			}
			for _, t := range sc.edits {
				if p := r.rel(t, false); p != "" {
					r.add(p, true)
				}
			}
		}
	}
	sort.Slice(r.out, func(i, j int) bool {
		if r.out[i].path != r.out[j].path {
			return r.out[i].path < r.out[j].path
		}
		return !r.out[i].write && r.out[j].write
	})
	return r.out
}

// staticPrefix returns the directory part of a glob pattern before its first wildcard.
func staticPrefix(pat string) string {
	i := strings.IndexAny(pat, "*?[{")
	if i < 0 {
		return pat
	}
	j := strings.LastIndexByte(pat[:i], '/')
	if j < 0 {
		return "."
	}
	if j == 0 {
		return "/"
	}
	return pat[:j]
}

type simpleCmd struct {
	cd     *string
	args   []string
	writes []string
	edits  []string
}

var (
	textCmds = map[string]bool{"echo": true, "printf": true}
	keywords = map[string]bool{"do": true, "then": true, "else": true, "elif": true, "if": true,
		"while": true, "until": true, "!": true, "{": true, "}": true, "time": true, "exec": true,
		"command": true, "builtin": true, "nohup": true, "nice": true, "env": true}
	// wrapper options that take the next word as their value
	wrapperOptArgs = map[string]map[string]bool{
		"sudo":  {"-u": true, "-g": true, "-C": true, "-h": true, "-p": true, "-U": true},
		"xargs": {"-I": true, "-n": true, "-P": true, "-L": true, "-s": true, "-d": true, "-E": true, "-a": true},
		"nice":  {"-n": true},
		"env":   {"-u": true, "-C": true},
	}
	plainWrites = map[string]bool{"tee": true, "rm": true, "touch": true, "mkdir": true, "rmdir": true,
		"truncate": true, "unlink": true, "shred": true}
	copyCmds = map[string]bool{"cp": true, "mv": true, "install": true, "ln": true, "rsync": true}
)

func isAssignment(w string) bool {
	i := strings.IndexByte(w, '=')
	if i <= 0 {
		return false
	}
	for j := 0; j < i; j++ {
		c := w[j]
		if !(c == '_' || c >= 'A' && c <= 'Z' || c >= 'a' && c <= 'z' || j > 0 && c >= '0' && c <= '9') {
			return false
		}
	}
	return true
}

// stripPrefix drops shell keywords, VAR=value assignments and wrapper commands
// (sudo, xargs, env, nice, ...) so the real command name comes first.
func stripPrefix(words []string) []string {
	for len(words) > 0 {
		w := words[0]
		name := filepath.Base(w)
		switch {
		case isAssignment(w):
			words = words[1:]
		case keywords[name]:
			words = words[1:]
			if opt := wrapperOptArgs[name]; opt != nil {
				words = skipOpts(words, opt)
			}
		case name == "sudo" || name == "xargs" || name == "doas":
			words = skipOpts(words[1:], wrapperOptArgs[name])
		default:
			return words
		}
	}
	return words
}

func skipOpts(words []string, withArg map[string]bool) []string {
	for len(words) > 0 && strings.HasPrefix(words[0], "-") && len(words[0]) > 1 {
		if words[0] == "--" {
			return words[1:]
		}
		if withArg[words[0]] && len(words) > 1 {
			words = words[2:]
			continue
		}
		words = words[1:]
	}
	return words
}

// parse splits a shell command into simple commands. args holds words that may
// be paths read; writes holds redirect targets and the files a command creates,
// moves or removes; edits holds files changed in place (sed -i, perl -i).
func parse(cmd string) []simpleCmd {
	toks := tokenize(cmd)
	var out []simpleCmd
	var words, redirs, inputs []string
	flush := func() {
		if len(words) == 0 && len(redirs) == 0 && len(inputs) == 0 {
			return
		}
		sc := simpleCmd{writes: redirs, args: inputs}
		words = stripPrefix(words)
		if len(words) > 0 && filepath.Base(words[0]) == "git" && len(words) > 1 {
			sub := skipOpts(words[1:], map[string]bool{"-C": true, "-c": true})
			if len(sub) > 0 && (sub[0] == "mv" || sub[0] == "rm") {
				words = sub
			}
		}
		name := ""
		if len(words) > 0 {
			name = filepath.Base(words[0])
		}
		var argv []string
		if len(words) > 1 {
			argv = words[1:]
		}
		var operands []string
		inPlace := false
		target := ""
		for i := 0; i < len(argv); i++ {
			a := argv[i]
			if !strings.HasPrefix(a, "-") || len(a) == 1 || name == "find" {
				operands = append(operands, a)
				continue
			}
			switch {
			case (name == "sed" || name == "perl") && isInPlaceFlag(name, a):
				inPlace = true
			case copyCmds[name] && (a == "-t" || a == "--target-directory") && i+1 < len(argv):
				target = argv[i+1]
				i++
			case copyCmds[name] && strings.HasPrefix(a, "--target-directory="):
				target = a[len("--target-directory="):]
			case copyCmds[name] && strings.HasPrefix(a, "-t") && len(a) > 2 && !strings.HasPrefix(a, "--"):
				target = a[2:]
			case (name == "sed" || name == "perl") && takesScriptArg(name, a) && i+1 < len(argv):
				i++
			}
		}
		switch {
		case name == "cd" || name == "pushd":
			dir := "~"
			if len(operands) > 0 {
				dir = operands[0]
			}
			sc.cd = &dir
		case textCmds[name]:
		case plainWrites[name]:
			sc.writes = append(sc.writes, operands...)
		case name == "find":
			starts, deletes := findStarts(argv)
			if deletes {
				sc.writes = append(sc.writes, starts...)
			} else {
				sc.args = append(sc.args, starts...)
			}
		case copyCmds[name]:
			srcs := operands
			if target != "" {
				sc.writes = append(sc.writes, target)
			} else if len(operands) > 0 {
				sc.writes = append(sc.writes, operands[len(operands)-1])
				srcs = operands[:len(operands)-1]
			}
			if name == "mv" {
				sc.writes = append(sc.writes, srcs...)
			} else {
				sc.args = append(sc.args, srcs...)
			}
		case inPlace:
			sc.edits = append(sc.edits, operands...)
		default:
			sc.args = append(sc.args, argv...)
		}
		out = append(out, sc)
		words, redirs, inputs = nil, nil, nil
	}
	for i := 0; i < len(toks); i++ {
		t := toks[i]
		switch t.op {
		case "sep":
			flush()
		case "redir-out":
			if i+1 < len(toks) && toks[i+1].op == "" {
				redirs = append(redirs, toks[i+1].s)
				i++
			}
		case "redir-in":
			if i+1 < len(toks) && toks[i+1].op == "" {
				inputs = append(inputs, toks[i+1].s)
				i++
			}
		case "skip":
			if i+1 < len(toks) && toks[i+1].op == "" {
				i++
			}
		default:
			words = append(words, t.s)
		}
	}
	flush()
	return out
}

// findStarts returns find's starting paths and whether the expression deletes.
func findStarts(argv []string) ([]string, bool) {
	var starts []string
	i := 0
	for i < len(argv) && strings.HasPrefix(argv[i], "-") && len(argv[i]) == 2 && strings.ContainsRune("HLPEXdsx", rune(argv[i][1])) {
		i++
	}
	for ; i < len(argv); i++ {
		a := argv[i]
		if strings.HasPrefix(a, "-") || a == "(" || a == "!" {
			break
		}
		starts = append(starts, a)
	}
	deletes := false
	for j := i; j < len(argv); j++ {
		if argv[j] == "-delete" || (argv[j] == "-exec" || argv[j] == "-execdir" || argv[j] == "-ok") && j+1 < len(argv) && (filepath.Base(argv[j+1]) == "rm" || filepath.Base(argv[j+1]) == "mv") {
			deletes = true
		}
	}
	if len(starts) == 0 {
		starts = []string{"."}
	}
	return starts, deletes
}

type token struct {
	s  string
	op string
}

type heredoc struct {
	word string
	tabs bool
}

// tokenize splits a command into words and operators with POSIX shell quoting.
// Heredoc bodies and arithmetic ($(( )), (( ))) are dropped: they are text and
// numbers, not paths.
func tokenize(cmd string) []token {
	var toks []token
	var cur strings.Builder
	have := false
	var pending []heredoc
	emit := func() {
		if have {
			toks = append(toks, token{s: cur.String()})
			cur.Reset()
			have = false
		}
	}
	n := len(cmd)
	for i := 0; i < n && len(toks) < maxTokens; i++ {
		c := cmd[i]
		switch {
		case c == '\\' && i+1 < n:
			i++
			if cmd[i] != '\n' {
				cur.WriteByte(cmd[i])
				have = true
			}
		case c == '\'':
			j := strings.IndexByte(cmd[i+1:], '\'')
			if j < 0 {
				j = n - i - 1
			}
			cur.WriteString(cmd[i+1 : i+1+j])
			have = true
			i += j + 1
		case c == '"':
			j := i + 1
			for j < n && cmd[j] != '"' {
				if cmd[j] == '\\' && j+1 < n {
					j++
				}
				j++
			}
			cur.WriteString(strings.ReplaceAll(cmd[i+1:min(j, n)], `\"`, `"`))
			have = true
			i = j
		case c == '(' && i+1 < n && cmd[i+1] == '(':
			emit()
			i = skipArith(cmd, i+2)
			toks = append(toks, token{op: "sep"})
		case c == ' ' || c == '\t':
			emit()
		case c == '\n':
			emit()
			toks = append(toks, token{op: "sep"})
			if len(pending) > 0 {
				i = skipBodies(cmd, i+1, pending) - 1
				pending = nil
			}
		case c == ';' || c == '|' || c == '&' || c == '(' || c == ')':
			if c == '&' && i+1 < n && cmd[i+1] == '>' {
				emit()
				i++
				if i+1 < n && cmd[i+1] == '>' {
					i++
				}
				toks = append(toks, token{op: "redir-out"})
				continue
			}
			emit()
			toks = append(toks, token{op: "sep"})
		case c == '>':
			if have && isDigits(cur.String()) {
				cur.Reset()
				have = false
			} else {
				emit()
			}
			if i+1 < n && cmd[i+1] == '>' {
				i++
			}
			if i+1 < n && cmd[i+1] == '&' {
				i++
				k := i + 1
				for k < n && (cmd[k] == ' ' || cmd[k] == '\t') {
					k++
				}
				e := k
				for e < n && (cmd[e] >= '0' && cmd[e] <= '9' || cmd[e] == '-') {
					e++
				}
				if e > k && (e == n || strings.IndexByte(" \t\n;|&)", cmd[e]) >= 0) {
					i = e - 1
					continue
				}
			}
			if i+1 < n && cmd[i+1] == '|' {
				i++
			}
			toks = append(toks, token{op: "redir-out"})
		case c == '<':
			emit()
			if i+2 < n && cmd[i+1] == '<' && cmd[i+2] == '<' {
				i += 2
				toks = append(toks, token{op: "skip"})
				continue
			}
			if i+1 < n && cmd[i+1] == '<' {
				i += 2
				tabs := false
				if i < n && cmd[i] == '-' {
					tabs = true
					i++
				}
				for i < n && (cmd[i] == ' ' || cmd[i] == '\t') {
					i++
				}
				word, end := heredocWord(cmd, i)
				if word != "" {
					pending = append(pending, heredoc{word, tabs})
				}
				i = end - 1
				continue
			}
			if i+1 < n && (cmd[i+1] == '(' || cmd[i+1] == '&' || cmd[i+1] == '>') {
				i++
				if cmd[i] == '(' {
					toks = append(toks, token{op: "sep"})
				}
				continue
			}
			toks = append(toks, token{op: "redir-in"})
		default:
			cur.WriteByte(c)
			have = true
		}
	}
	emit()
	return toks
}

// heredocWord reads a heredoc delimiter starting at i, removing quotes, and
// returns it with the index just past it.
func heredocWord(cmd string, i int) (string, int) {
	var w strings.Builder
	n := len(cmd)
	for i < n {
		c := cmd[i]
		switch {
		case c == '\'' || c == '"':
			j := strings.IndexByte(cmd[i+1:], c)
			if j < 0 {
				return w.String(), n
			}
			w.WriteString(cmd[i+1 : i+1+j])
			i += j + 2
		case c == '\\' && i+1 < n:
			w.WriteByte(cmd[i+1])
			i += 2
		case strings.IndexByte(" \t\n;|&<>()", c) >= 0:
			return w.String(), i
		default:
			w.WriteByte(c)
			i++
		}
	}
	return w.String(), i
}

// skipBodies skips heredoc bodies that start at i, in order, and returns the
// index of the first byte after the last delimiter line.
func skipBodies(cmd string, i int, docs []heredoc) int {
	n := len(cmd)
	for _, d := range docs {
		for i < n {
			e := strings.IndexByte(cmd[i:], '\n')
			line := cmd[i:]
			next := n
			if e >= 0 {
				line = cmd[i : i+e]
				next = i + e + 1
			}
			if d.tabs {
				line = strings.TrimLeft(line, "\t")
			}
			i = next
			if line == d.word {
				break
			}
		}
	}
	return i
}

// skipArith returns the index of the second ')' closing an arithmetic block opened at i.
func skipArith(cmd string, i int) int {
	depth := 2
	for ; i < len(cmd); i++ {
		switch cmd[i] {
		case '(':
			depth++
		case ')':
			depth--
			if depth == 0 {
				return i
			}
		}
	}
	return len(cmd) - 1
}

// isInPlaceFlag reports whether a sed or perl option bundle turns on in-place editing.
func isInPlaceFlag(name, a string) bool {
	if strings.HasPrefix(a, "--") {
		return strings.HasPrefix(a, "--in-place")
	}
	for _, c := range a[1:] {
		if c == 'i' {
			return true
		}
		if name == "sed" && strings.ContainsRune("ef", c) {
			return false
		}
		if name == "perl" && strings.ContainsRune("eEMmIxCld0D", c) {
			return false
		}
	}
	return false
}

// takesScriptArg reports whether an option bundle ends in a flag whose value is the next word.
func takesScriptArg(name, a string) bool {
	if strings.HasPrefix(a, "--") {
		return a == "--expression" || a == "--file"
	}
	last := a[len(a)-1]
	if name == "sed" {
		return last == 'e' || last == 'f'
	}
	return last == 'e' || last == 'E'
}

func isDigits(s string) bool {
	if s == "" {
		return false
	}
	for i := 0; i < len(s); i++ {
		if s[i] < '0' || s[i] > '9' {
			return false
		}
	}
	return true
}

// classify tags the session from the first 8 KB of the main transcript, where
// the scheduled-task wrapper appears. Subagent transcripts map to their parent's.
func classify(tp string) (kind, task string) {
	if i := strings.Index(tp, "/subagents/"); i >= 0 {
		tp = tp[:i] + ".jsonl"
	}
	head := make([]byte, 8192)
	if f, err := os.Open(tp); err == nil {
		n, _ := io.ReadFull(f, head)
		head = head[:n]
		_ = f.Close()
	} else {
		head = nil
	}
	compileOnce.Do(compile)
	if m := taskRe.FindSubmatch(head); m != nil {
		task = string(m[1])
		if task == env("WIKI_NIGHTLY_TASK", nightlyTask) {
			return "nightly", task
		}
		return "scheduled", task
	}
	if rm := env("WIKI_REVIEW_MARKER", reviewMarker); rm != "" {
		if re, err := regexp.Compile(rm); err == nil && re.Match(head) {
			return "pr-review", ""
		}
	}
	return "interactive", ""
}
