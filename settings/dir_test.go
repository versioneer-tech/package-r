package settings

import "testing"

func TestResolveUserScopePreservesExplicitScopeAndNormalizesRoot(t *testing.T) {
	set := Settings{CreateUserDir: true}
	for _, scope := range []string{"", ".", "/", "/projects"} {
		t.Run(scope, func(t *testing.T) {
			want := "/"
			if scope == "/projects" {
				want = scope
			}
			got, err := set.ResolveUserScope("alice", scope)
			if err != nil {
				t.Fatal(err)
			}
			if got != want {
				t.Fatalf("expected scope %q, got %q", want, got)
			}
		})
	}
}
