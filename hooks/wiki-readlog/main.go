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
	maxCommand = 64 << 10
	maxTokens  = 4000
	maxPaths   = 200
	maxPathLen = 300
)

var (
	heredocRe, taskRe *regexp.Regexp
	compileOnce       sync.Once
)

func compile() {
	heredocRe = regexp.MustCompile(`<<(-?)[ \t]*(?:'([A-Za-z_][A-Za-z0-9_]*)'|"([A-Za-z_][A-Za-z0-9_]*)"|\\?([A-Za-z_][A-Za-z0-9_]*))`)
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
	if err != nil || !bytes.Contains(raw, []byte(filepath.Base(root))) {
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
	r := resolver{root: root, cwd: in.Cwd, home: home}
	reads, writes := r.collect(in.ToolName, ti)
	if len(reads) == 0 {
		return
	}
	kind, task := classify(in.TranscriptPath)
	ts := time.Now().UTC().Format(time.RFC3339)

	var buf bytes.Buffer
	enc := json.NewEncoder(&buf)
	enc.SetEscapeHTML(false)
	for _, p := range reads {
		_ = enc.Encode(record{
			Ts: ts, SessionID: in.SessionID, Cwd: in.Cwd, Tool: in.ToolName, Path: p,
			Kind: kind, Task: task, Agent: in.AgentID, Write: writes[p],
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
	seen            map[string]bool
	out             []string
}

// rel maps a token to a wiki-relative path, or "" when it is outside the wiki.
// Relative tokens must exist on disk, so grep patterns and words are not taken for paths.
func (r *resolver) rel(tok string, mustExist bool) string {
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
	abs := tok
	if !filepath.IsAbs(abs) {
		if r.cwd == "" || !filepath.IsAbs(r.cwd) {
			return ""
		}
		abs = filepath.Join(r.cwd, tok)
		if mustExist {
			if _, err := os.Stat(abs); err != nil {
				return ""
			}
		}
	}
	abs = filepath.Clean(abs)
	if abs == r.root {
		return "."
	}
	if !strings.HasPrefix(abs, r.root+string(filepath.Separator)) {
		return ""
	}
	p := abs[len(r.root)+1:]
	if len(p) > maxPathLen {
		return ""
	}
	return p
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

func (r *resolver) add(p string) {
	if p == "" || r.seen[p] || len(r.out) >= maxPaths {
		return
	}
	r.seen[p] = true
	r.out = append(r.out, p)
}

func (r *resolver) collect(tool string, ti toolInput) ([]string, map[string]bool) {
	r.seen = map[string]bool{}
	writes := map[string]bool{}
	switch tool {
	case "Read":
		r.add(r.rel(ti.FilePath, false))
	case "Grep":
		if ti.Path == "" {
			r.add(r.rel(".", true))
		} else {
			r.add(r.rel(ti.Path, false))
		}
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
		r.add(r.rel(base, false))
	case "Bash":
		cmd := ti.Command
		if len(cmd) > maxCommand {
			cmd = cmd[:maxCommand]
		}
		for _, sc := range parse(stripHeredocs(cmd)) {
			if sc.cd != nil {
				r.chdir(*sc.cd)
				continue
			}
			for _, t := range sc.args {
				if p := r.rel(t, true); p != "" {
					r.add(p)
				}
			}
			for _, t := range sc.writes {
				if p := r.rel(t, false); p != "" {
					r.add(p)
					writes[p] = true
				}
			}
			for _, t := range sc.edits {
				if p := r.rel(t, true); p != "" {
					r.add(p)
					writes[p] = true
				}
			}
		}
	}
	sort.Strings(r.out)
	return r.out, writes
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

// stripHeredocs blanks heredoc bodies, which are text being written or fed to a
// program, not paths being read.
func stripHeredocs(cmd string) string {
	if !strings.Contains(cmd, "<<") {
		return cmd
	}
	compileOnce.Do(compile)
	lines := strings.Split(cmd, "\n")
	var out []string
	var pending []struct {
		word string
		tabs bool
	}
	for _, ln := range lines {
		if len(pending) > 0 {
			cand := ln
			if pending[0].tabs {
				cand = strings.TrimLeft(ln, "\t")
			}
			if cand == pending[0].word {
				pending = pending[1:]
			}
			continue
		}
		out = append(out, ln)
		for _, m := range heredocRe.FindAllStringSubmatch(ln, -1) {
			if strings.Contains(m[0], "<<<") {
				continue
			}
			w := m[2] + m[3] + m[4]
			pending = append(pending, struct {
				word string
				tabs bool
			}{w, m[1] == "-"})
		}
	}
	return strings.Join(out, "\n")
}

type simpleCmd struct {
	cd     *string
	args   []string
	writes []string
	edits  []string
}

var textCmds = map[string]bool{"echo": true, "printf": true}

// parse splits a shell command into simple commands. args holds words that may
// be paths read; writes holds redirect targets and the files a command modifies.
func parse(cmd string) []simpleCmd {
	toks := tokenize(cmd)
	var out []simpleCmd
	var words, redirs, inputs []string
	flush := func() {
		if len(words) == 0 && len(redirs) == 0 && len(inputs) == 0 {
			return
		}
		sc := simpleCmd{writes: redirs, args: inputs}
		name := ""
		if len(words) > 0 {
			name = filepath.Base(words[0])
		}
		argv := []string{}
		if len(words) > 1 {
			argv = words[1:]
		}
		var operands []string
		inPlace := false
		for _, a := range argv {
			if strings.HasPrefix(a, "-") && len(a) > 1 {
				if (name == "sed" || name == "perl") && isInPlaceFlag(name, a) {
					inPlace = true
				}
				continue
			}
			operands = append(operands, a)
		}
		switch {
		case name == "cd" || name == "pushd":
			dir := "~"
			if len(operands) > 0 {
				dir = operands[0]
			}
			sc.cd = &dir
		case textCmds[name]:
		case name == "tee", name == "rm", name == "touch", name == "mkdir", name == "rmdir", name == "truncate":
			sc.writes = append(sc.writes, operands...)
		case name == "cp" || name == "mv" || name == "install" || name == "ln" || name == "rsync":
			if len(operands) > 0 {
				dst := operands[len(operands)-1]
				srcs := operands[:len(operands)-1]
				sc.writes = append(sc.writes, dst)
				if name == "mv" {
					sc.writes = append(sc.writes, srcs...)
				} else {
					sc.args = append(sc.args, srcs...)
				}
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
		case "herestr":
			i++
		default:
			words = append(words, t.s)
		}
	}
	flush()
	return out
}

type token struct {
	s  string
	op string
}

func tokenize(cmd string) []token {
	var toks []token
	var cur strings.Builder
	have := false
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
		case c == ' ' || c == '\t':
			emit()
		case c == '\n' || c == ';' || c == '|' || c == '&' || c == '(' || c == ')':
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
			fd := cur.String()
			if have && isDigits(fd) {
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
				for i+1 < n && (cmd[i+1] >= '0' && cmd[i+1] <= '9' || cmd[i+1] == '-') {
					i++
				}
				continue
			}
			if i+1 < n && cmd[i+1] == '|' {
				i++
			}
			toks = append(toks, token{op: "redir-out"})
		case c == '<':
			emit()
			if i+2 < n && cmd[i+1] == '<' && cmd[i+2] == '<' {
				i += 2
				toks = append(toks, token{op: "herestr"})
				continue
			}
			if i+1 < n && cmd[i+1] == '<' {
				i++
				for i+1 < n && (cmd[i+1] == '-' || cmd[i+1] == ' ' || cmd[i+1] == '\t') {
					i++
				}
				toks = append(toks, token{op: "herestr"})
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

func isInPlaceFlag(name, a string) bool {
	if strings.HasPrefix(a, "--") {
		return strings.HasPrefix(a, "--in-place")
	}
	if name == "sed" {
		return strings.HasPrefix(a, "-i")
	}
	return strings.ContainsRune(a[1:], 'i')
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
