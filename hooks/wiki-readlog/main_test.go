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
	res := result{reads: []string{}}
	for _, a := range r.collect("Bash", toolInput{Command: cmd}) {
		if a.write {
			res.writes = append(res.writes, a.path)
		} else {
			res.reads = append(res.reads, a.path)
		}
	}
	return res
}

func rd(p ...string) []string { return p }

func norm(r result) result {
	if len(r.reads) == 0 {
		r.reads = nil
	}
	if len(r.writes) == 0 {
		r.writes = nil
	}
	return r
}

func TestBashPaths(t *testing.T) {
	root := wikiFixture(t)
	sub := filepath.Join(root, "wiki", "projects")
	cases := []struct {
		name, cwd, cmd string
		want           result
	}{
		{"absolute read", "/x", "cat " + root + "/wiki/projects/a.md", result{rd("wiki/projects/a.md"), nil}},
		{"bare dir", root, "grep -r foo wiki/", result{rd("wiki"), nil}},
		{"bare dir no slash", root, "ls wiki", result{rd("wiki"), nil}},
		{"dot slash", root, "cat ./wiki/projects/a.md", result{rd("wiki/projects/a.md"), nil}},
		{"parent from subdir", sub, "head ../../index.md b.md", result{rd("index.md", "wiki/projects/b.md"), nil}},
		{"space in quoted name", "/x", `cat "` + root + `/wiki/projects/My Page.md"`, result{rd("wiki/projects/My Page.md"), nil}},
		{"escaped space", root, `cat wiki/projects/My\ Page.md`, result{rd("wiki/projects/My Page.md"), nil}},
		{"accent", root, "cat wiki/people/José.md", result{rd("wiki/people/José.md"), nil}},
		{"glob word", root, "cat wiki/projects/*.md", result{rd("wiki/projects"), nil}},
		{"sibling dir", "/x", "cat " + root + "-old/index.md", result{rd(), nil}},
		{"dotdot escape", "/x", "cat " + root + "/../secret.md", result{rd(), nil}},
		{"grep pattern is not a path", root, "grep -rn 'wiki/nothing-here' .", result{rd("."), nil}},
		{"commit message", "/x", `git commit -m "` + root + `/wiki/projects/a.md: rewrote the comp section"`, result{rd(), nil}},
		{"gh body", "/x", `gh pr create --body "see ` + root + `/index.md and more"`, result{rd(), nil}},
		{"heredoc body", root, "cat > /dev/null <<'EOF'\nsee wiki/projects/a.md and " + root + "/log.md\nEOF\nhead index.md", result{rd("index.md"), nil}},
		{"heredoc quoted dash delimiter", root, "cat > /tmp/n.md <<\"END-NOTE\"\n" + root + "/wiki/people/José.md is on leave\nEND-NOTE\nhead index.md", result{rd("index.md"), nil}},
		{"heredoc tab strip", root, "cat <<-EOF\n\twiki/projects/a.md\n\tEOF\nhead log.md", result{rd("log.md"), nil}},
		{"shift in quotes", root, `python3 -c "print(1<<x)"` + "\ncat wiki/projects/a.md", result{rd("wiki/projects/a.md"), nil}},
		{"arithmetic shift", root, "echo $((1<<b))\ncat wiki/projects/a.md", result{rd("wiki/projects/a.md"), nil}},
		{"echo body", root, "echo wiki/projects/a.md " + root + "/log.md >> log.md", result{rd(), rd("log.md")}},
		{"cp source is a read", root, "cp wiki/projects/a.md wiki/projects/b.md", result{rd("wiki/projects/a.md"), rd("wiki/projects/b.md")}},
		{"cp -t", root, "cp -t wiki/concepts wiki/projects/a.md", result{rd("wiki/projects/a.md"), rd("wiki/concepts")}},
		{"mv moves both", root, "mv wiki/projects/a.md wiki/concepts/", result{rd(), rd("wiki/concepts", "wiki/projects/a.md")}},
		{"git mv", root, "git mv wiki/projects/a.md wiki/projects/z.md", result{rd(), rd("wiki/projects/a.md", "wiki/projects/z.md")}},
		{"same basename redirect", root, "cat wiki/projects/a.md > /tmp/a.md", result{rd("wiki/projects/a.md"), nil}},
		{"sed -i elsewhere", root, "sed -i '' s/x/y/ wiki/projects/a.md; cat wiki/projects/b.md", result{rd("wiki/projects/b.md"), rd("wiki/projects/a.md")}},
		{"sed -n is a read", root, "sed -n 1,5p wiki/projects/a.md", result{rd("wiki/projects/a.md"), nil}},
		{"perl -M is a read", root, "perl -MList::Util=sum -ne print wiki/projects/a.md", result{rd("wiki/projects/a.md"), nil}},
		{"perl -pi is a write", root, "perl -pi -e 's/a/b/' wiki/projects/a.md", result{rd(), rd("wiki/projects/a.md")}},
		{"stderr redirect", root, "cat index.md 2>/dev/null", result{rd("index.md"), nil}},
		{"fd dup", root, "cat index.md >&2", result{rd("index.md"), nil}},
		{">& file", root, "cat index.md >& log.md", result{rd("index.md"), rd("log.md")}},
		{"input redirect", root, "wc -l < log.md", result{rd("log.md"), nil}},
		{"tee", root, "cat index.md | tee -a log.md", result{rd("index.md"), rd("log.md")}},
		{"rm in loop", root, "for f in a; do rm " + root + "/log.md; done", result{rd(), rd("log.md")}},
		{"sudo rm", root, "sudo -u me rm log.md", result{rd(), rd("log.md")}},
		{"xargs rm", root, "ls | xargs -n 1 rm log.md", result{rd(), rd("log.md")}},
		{"env prefix", root, "FOO=1 rm log.md", result{rd(), rd("log.md")}},
		{"find -delete", root, "find wiki/concepts -name '*.md' -delete", result{rd(), rd("wiki/concepts")}},
		{"find read", root, "find wiki/concepts -name '*.md'", result{rd("wiki/concepts"), nil}},
		{"unexpanded var", root, "mkdir -p $T/a && cp x.md $OUT/copy.md", result{rd(), nil}},
		{"read and write one path", root, "cat log.md > /tmp/x; cp /tmp/x log.md", result{rd("log.md"), rd("log.md")}},
		{"new file in existing dir", root, "echo hi > wiki/projects/new.md", result{rd(), rd("wiki/projects/new.md")}},
		{"write into missing dir", root, "echo hi > wiki/nope/new.md", result{rd(), nil}},
		{"cd out of the wiki", root, "cd /tmp && mv x.new x && cat index.md", result{rd(), nil}},
		{"cd into the wiki", "/x", "cd " + root + "/wiki && cat projects/a.md", result{rd("wiki/projects/a.md"), nil}},
		{"cd to a variable", root, "cd $DIR; rm log.md", result{rd(), nil}},
	}
	for _, c := range cases {
		got := norm(bash(root, c.cwd, c.cmd))
		if !reflect.DeepEqual(got, norm(c.want)) {
			t.Errorf("%s: got %+v want %+v", c.name, got, c.want)
		}
	}
}

func TestCaseFold(t *testing.T) {
	root := wikiFixture(t)
	r := resolver{root: root, cwd: "/x", fold: true}
	upper := strings.Replace(root, "/wiki", "/WIKI", 1)
	if _, err := os.Stat(upper); err != nil {
		t.Skip("case-sensitive filesystem")
	}
	got := r.collect("Read", toolInput{FilePath: upper + "/index.md"})
	if len(got) != 1 || got[0].path != "index.md" {
		t.Errorf("fold: %+v", got)
	}
}

func TestToolFields(t *testing.T) {
	root := wikiFixture(t)
	r := resolver{root: root, cwd: root}
	if got := r.collect("Grep", toolInput{Pattern: "wiki/projects/a.md"}); len(got) != 1 || got[0].path != "." {
		t.Errorf("grep without path: %v", got)
	}
	r = resolver{root: root, cwd: "/x"}
	if got := r.collect("Glob", toolInput{Pattern: root + "/wiki/projects/*.md"}); len(got) != 1 || got[0].path != "wiki/projects" {
		t.Errorf("glob: %v", got)
	}
	r = resolver{root: root, cwd: "/x"}
	if got := r.collect("Read", toolInput{FilePath: root + "/wiki/projects/My Page.md"}); len(got) != 1 || got[0].path != "wiki/projects/My Page.md" {
		t.Errorf("read with space: %v", got)
	}
	r = resolver{root: root, cwd: "/x"}
	if got := r.collect("Read", toolInput{FilePath: root + "/wiki/projects/missing.md"}); len(got) != 0 {
		t.Errorf("read of a missing file: %v", got)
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
		b.WriteString("cat " + root + "/wiki/projects/a.md > " + root + "/w" + strings.Repeat("z", i%30) + ".md; ")
	}
	start := time.Now()
	res := bash(root, root, b.String())
	if d := time.Since(start); d > 300*time.Millisecond {
		t.Errorf("took %v", d)
	}
	if len(res.reads)+len(res.writes) > maxPaths {
		t.Errorf("%d paths, cap %d", len(res.reads)+len(res.writes), maxPaths)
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
