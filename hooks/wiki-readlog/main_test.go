package main

import (
	"os"
	"path/filepath"
	"reflect"
	"strings"
	"testing"
	"time"
)

func wikiFixture(t *testing.T) string {
	t.Helper()
	root := filepath.Join(t.TempDir(), "wiki")
	for _, f := range []string{"index.md", "log.md", "wiki/projects/a.md", "wiki/projects/b.md", "wiki/projects/My Page.md", "wiki/people/José.md", "wiki/concepts/c.md"} {
		p := filepath.Join(root, f)
		if err := os.MkdirAll(filepath.Dir(p), 0o755); err != nil {
			t.Fatal(err)
		}
		if err := os.WriteFile(p, []byte("x"), 0o644); err != nil {
			t.Fatal(err)
		}
	}
	return root
}

type result struct {
	reads  []string
	writes []string
}

func bash(root, cwd, cmd string) result {
	r := resolver{root: root, cwd: cwd}
	reads, w := r.collect("Bash", toolInput{Command: cmd})
	var ws []string
	for _, p := range reads {
		if w[p] {
			ws = append(ws, p)
		}
	}
	if reads == nil {
		reads = []string{}
	}
	return result{reads, ws}
}

func TestBashPaths(t *testing.T) {
	root := wikiFixture(t)
	sub := filepath.Join(root, "wiki", "projects")
	cases := []struct {
		name, cwd, cmd string
		want           result
	}{
		{"absolute read", "/x", "cat " + root + "/wiki/projects/a.md", result{[]string{"wiki/projects/a.md"}, nil}},
		{"bare dir", root, "grep -r foo wiki/", result{[]string{"wiki"}, nil}},
		{"bare dir no slash", root, "ls wiki", result{[]string{"wiki"}, nil}},
		{"dot slash", root, "cat ./wiki/projects/a.md", result{[]string{"wiki/projects/a.md"}, nil}},
		{"parent from subdir", sub, "head ../../index.md b.md", result{[]string{"index.md", "wiki/projects/b.md"}, nil}},
		{"space in quoted name", "/x", `cat "` + root + `/wiki/projects/My Page.md"`, result{[]string{"wiki/projects/My Page.md"}, nil}},
		{"escaped space", root, `cat wiki/projects/My\ Page.md`, result{[]string{"wiki/projects/My Page.md"}, nil}},
		{"accent", root, "cat wiki/people/José.md", result{[]string{"wiki/people/José.md"}, nil}},
		{"sibling dir", "/x", "cat " + root + "-old/index.md", result{[]string{}, nil}},
		{"dotdot escape", "/x", "cat " + root + "/../secret.md", result{[]string{}, nil}},
		{"grep pattern is not a path", root, "grep -rn 'wiki/nothing-here' .", result{[]string{"."}, nil}},
		{"heredoc body", root, "cat > /dev/null <<'EOF'\nsee wiki/projects/a.md and " + root + "/log.md\nEOF\nhead index.md", result{[]string{"index.md"}, nil}},
		{"echo body", root, "echo wiki/projects/a.md " + root + "/log.md >> log.md", result{[]string{"log.md"}, []string{"log.md"}}},
		{"cp source is a read", root, "cp wiki/projects/a.md wiki/projects/b.md", result{[]string{"wiki/projects/a.md", "wiki/projects/b.md"}, []string{"wiki/projects/b.md"}}},
		{"mv moves both", root, "mv wiki/projects/a.md wiki/concepts/", result{[]string{"wiki/concepts", "wiki/projects/a.md"}, []string{"wiki/concepts", "wiki/projects/a.md"}}},
		{"same basename redirect", root, "cat wiki/projects/a.md > /tmp/a.md", result{[]string{"wiki/projects/a.md"}, nil}},
		{"sed -i elsewhere", root, "sed -i '' s/x/y/ wiki/projects/a.md; cat wiki/projects/b.md", result{[]string{"wiki/projects/a.md", "wiki/projects/b.md"}, []string{"wiki/projects/a.md"}}},
		{"sed -n is a read", root, "sed -n 1,5p wiki/projects/a.md", result{[]string{"wiki/projects/a.md"}, nil}},
		{"stderr redirect", root, "cat index.md 2>/dev/null", result{[]string{"index.md"}, nil}},
		{"input redirect", root, "wc -l < log.md", result{[]string{"log.md"}, nil}},
		{"tee", root, "cat index.md | tee -a log.md", result{[]string{"index.md", "log.md"}, []string{"log.md"}}},
		{"cd out of the wiki", root, "cd /tmp && mv x.new x && cat index.md", result{[]string{}, nil}},
		{"cd into the wiki", "/x", "cd " + root + "/wiki && cat projects/a.md", result{[]string{"wiki/projects/a.md"}, nil}},
		{"cd to a variable", root, "cd $DIR; rm log.md", result{[]string{}, nil}},
	}
	for _, c := range cases {
		got := bash(root, c.cwd, c.cmd)
		if !reflect.DeepEqual(got, c.want) {
			t.Errorf("%s: got %+v want %+v", c.name, got, c.want)
		}
	}
}

func TestToolFields(t *testing.T) {
	root := wikiFixture(t)
	r := resolver{root: root, cwd: root}
	if got, _ := r.collect("Grep", toolInput{Pattern: "wiki/projects/a.md"}); !reflect.DeepEqual(got, []string{"."}) {
		t.Errorf("grep without path: %v", got)
	}
	r = resolver{root: root, cwd: "/x"}
	if got, _ := r.collect("Glob", toolInput{Pattern: root + "/wiki/projects/*.md"}); !reflect.DeepEqual(got, []string{"wiki/projects"}) {
		t.Errorf("glob: %v", got)
	}
	r = resolver{root: root, cwd: "/x"}
	if got, _ := r.collect("Read", toolInput{FilePath: root + "/wiki/projects/My Page.md"}); !reflect.DeepEqual(got, []string{"wiki/projects/My Page.md"}) {
		t.Errorf("read with space: %v", got)
	}
}

func TestLargeCommandIsFast(t *testing.T) {
	root := wikiFixture(t)
	var b strings.Builder
	b.WriteString("cat <<'EOF' > /dev/null\n")
	for i := 0; i < 5000; i++ {
		b.WriteString(root + "/wiki/projects/p" + strings.Repeat("x", i%40) + ".md\n")
	}
	b.WriteString("EOF\n")
	for i := 0; i < 2000; i++ {
		b.WriteString("cat " + root + "/wiki/projects/q" + strings.Repeat("y", i%50) + ".md > " + root + "/w" + strings.Repeat("z", i%30) + ".md; ")
	}
	start := time.Now()
	res := bash(root, root, b.String())
	if d := time.Since(start); d > 300*time.Millisecond {
		t.Errorf("took %v", d)
	}
	if len(res.reads) > maxPaths {
		t.Errorf("%d paths, cap %d", len(res.reads), maxPaths)
	}
}

func TestMovedRootIsNotRecreated(t *testing.T) {
	gone := filepath.Join(t.TempDir(), "moved-wiki")
	t.Setenv("WIKI_ROOT", gone)
	t.Setenv("WIKI_READS_LOG", "")
	in := `{"session_id":"s","cwd":"/x","tool_name":"Read","tool_input":{"file_path":"` + gone + `/index.md"}}`
	stdin, _ := os.CreateTemp(t.TempDir(), "in")
	_, _ = stdin.WriteString(in)
	_, _ = stdin.Seek(0, 0)
	old := os.Stdin
	os.Stdin = stdin
	defer func() { os.Stdin = old }()
	run()
	if _, err := os.Stat(gone); !os.IsNotExist(err) {
		t.Fatalf("root was recreated: %v", err)
	}
}
