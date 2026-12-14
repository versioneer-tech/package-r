package http

import (
	"net/http"
	"net/http/httptest"
	"os"
	"path/filepath"
	"testing"

	"github.com/versioneer-tech/package-r/rules"
	"github.com/versioneer-tech/package-r/settings"
	"github.com/versioneer-tech/package-r/users"
)

func TestTUSPostChecksWriteAccessBeforeChangingExistingFile(t *testing.T) {
	for _, test := range []struct {
		name    string
		modify  bool
		allowed bool
	}{
		{name: "create without modify", allowed: true},
		{name: "denied path", modify: true},
		{name: "allowed replacement", modify: true, allowed: true},
	} {
		t.Run(test.name, func(t *testing.T) {
			root, store, user := newPresignTestStorage(t)
			user.Perm = users.Permissions{Create: true, Modify: test.modify}
			if !test.allowed {
				user.Rules = []rules.Rule{{Path: "/upload.txt", Allow: false}}
			}
			if err := store.Users.Update(user); err != nil {
				t.Fatal(err)
			}
			filename := filepath.Join(root, "upload.txt")
			if err := os.WriteFile(filename, []byte("original"), 0o600); err != nil {
				t.Fatal(err)
			}
			req := httptest.NewRequest(http.MethodPost, "/api/tus/upload.txt?override=true", http.NoBody)
			req.Header.Set("X-Auth", newTestAuthToken(t, store, user))
			recorder := httptest.NewRecorder()
			handle(tusPostHandler(), "/api/tus", store, &settings.Server{Root: root}).ServeHTTP(recorder, req)
			wantStatus, wantContent := http.StatusForbidden, "original"
			if test.modify && test.allowed {
				wantStatus, wantContent = http.StatusCreated, ""
			}
			if recorder.Code != wantStatus {
				t.Fatalf("expected status %d, got %d", wantStatus, recorder.Code)
			}
			content, err := os.ReadFile(filename)
			if err != nil || string(content) != wantContent {
				t.Fatalf("unexpected stored content %q, error %v", content, err)
			}
		})
	}
}
