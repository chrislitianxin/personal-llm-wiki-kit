// wiki-readlog is a Claude Code PostToolUse hook for Read, Grep, Glob and Bash.
// It appends one JSON line per wiki path a tool call touched to
// $WIKI_ROOT/state/reads.jsonl. It logs paths only, never file contents or tool output.
// It always exits 0: a hook failure must never block a tool call.
//
// Build with the wiki root baked in (hooks do not always inherit your shell env):
//
//	go build -trimpath -ldflags="-s -w -X main.defaultRoot=$WIKI_ROOT" -o wiki-readlog .
//
// Environment overrides: WIKI_ROOT, WIKI_READS_LOG, WIKI_NIGHTLY_TASK (default "wiki-nightly").
package main

import (
	"bytes"
	"encoding/json"
	"io"
	"os"
	"path"
	"regexp"
	"sort"
	"strings"
	"time"
)

var defaultRoot = ""

var (
	absRe, relRe, taskRe *regexp.Regexp
)

func compile(root string) {
	alts := []string{regexp.QuoteMeta(root)}
	if home, err := os.UserHomeDir(); err == nil && strings.HasPrefix(root, home+"/") {
		alts = append(alts, `~`+regexp.QuoteMeta(root[len(home):]))
	}
	absRe = regexp.MustCompile(`(?:` + strings.Join(alts, "|") + `)((?:/[A-Za-z0-9_.@+-]+)*)`)
	relRe = regexp.MustCompile(`(?:^|[\s'"=(<>|;&])((?:wiki|sources|journal|meta|scripts|state)/[A-Za-z0-9_.@/+-]+|(?:index|log|now|inbox|CLAUDE|followups)\.md)`)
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
	Glob     string `json:"glob"`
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

func run() {
	root := strings.TrimRight(os.Getenv("WIKI_ROOT"), "/")
	if root == "" {
		root = strings.TrimRight(defaultRoot, "/")
	}
	if root == "" {
		return
	}
	raw, err := io.ReadAll(io.LimitReader(os.Stdin, 4<<20))
	if err != nil || !bytes.Contains(raw, []byte(path.Base(root))) {
		return
	}
	var in hookInput
	if json.Unmarshal(raw, &in) != nil {
		return
	}
	compile(root)
	var ti toolInput
	_ = json.Unmarshal(in.ToolInput, &ti)

	paths := collect(root, in, ti)
	if len(paths) == 0 {
		return
	}
	kind, task := classify(in.TranscriptPath)
	ts := time.Now().UTC().Format(time.RFC3339)

	var buf bytes.Buffer
	enc := json.NewEncoder(&buf)
	enc.SetEscapeHTML(false)
	for _, p := range paths {
		_ = enc.Encode(record{
			Ts: ts, SessionID: in.SessionID, Cwd: in.Cwd, Tool: in.ToolName, Path: p,
			Kind: kind, Task: task, Agent: in.AgentID,
			Write: in.ToolName == "Bash" && bashWrites(ti.Command, p),
		})
	}
	logPath := os.Getenv("WIKI_READS_LOG")
	if logPath == "" {
		logPath = root + "/state/reads.jsonl"
	}
	_ = os.MkdirAll(path.Dir(logPath), 0o755)
	f, err := os.OpenFile(logPath, os.O_APPEND|os.O_CREATE|os.O_WRONLY, 0o644)
	if err != nil {
		return
	}
	// One write call per hook keeps concurrent sessions' lines from interleaving.
	_, _ = f.Write(buf.Bytes())
	_ = f.Close()
}

func collect(root string, in hookInput, ti toolInput) []string {
	set := map[string]bool{}
	add := func(p string) {
		p = strings.TrimRight(p, ".,;:)'\"`}\\")
		p = path.Clean(p)
		p = strings.TrimPrefix(p, "/")
		if p == "" {
			p = "."
		}
		if strings.HasPrefix(p, "..") || len(p) > 300 {
			return
		}
		set[p] = true
	}
	for _, m := range absRe.FindAllStringSubmatch(string(in.ToolInput), -1) {
		add(m[1])
	}

	sub, inWiki := "", false
	if in.Cwd == root {
		inWiki = true
	} else if strings.HasPrefix(in.Cwd, root+"/") {
		inWiki, sub = true, in.Cwd[len(root)+1:]
	}
	if inWiki {
		fields := []string{ti.Command, ti.Glob}
		if in.ToolName == "Glob" {
			fields = append(fields, ti.Pattern)
		}
		if in.ToolName == "Read" && !strings.HasPrefix(ti.FilePath, "/") {
			fields = append(fields, ti.FilePath)
		}
		for _, f := range fields {
			for _, m := range relRe.FindAllStringSubmatch(f, -1) {
				add(path.Join(sub, m[1]))
			}
		}
		if in.ToolName == "Grep" || in.ToolName == "Glob" {
			switch {
			case ti.Path == "":
				add(sub)
			case !strings.HasPrefix(ti.Path, "/") && !strings.HasPrefix(ti.Path, "~"):
				add(path.Join(sub, ti.Path))
			}
		}
	}
	out := make([]string, 0, len(set))
	for p := range set {
		out = append(out, p)
	}
	sort.Strings(out)
	return out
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
	nightly := os.Getenv("WIKI_NIGHTLY_TASK")
	if nightly == "" {
		nightly = "wiki-nightly"
	}
	if m := taskRe.FindSubmatch(head); m != nil {
		task = string(m[1])
		if task == nightly {
			return "nightly", task
		}
		return "scheduled", task
	}
	return "interactive", ""
}

func bashWrites(cmd, p string) bool {
	if !strings.Contains(cmd, path.Base(p)) {
		return false
	}
	if regexp.MustCompile(`\b(sed|perl)\s+-i`).MatchString(cmd) {
		return true
	}
	base := regexp.QuoteMeta(path.Base(p))
	redirect, err := regexp.Compile(`(>>?|\btee(\s+-a)?|\b(mv|cp)\s+\S+)\s*[^\s|;&]*` + base + `(\s|$|['";|&)])`)
	return err == nil && redirect.MatchString(cmd)
}
