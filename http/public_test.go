package http

import (
	"encoding/json"
	"net/http"
	"net/http/httptest"
	"path/filepath"
	"testing"

	"github.com/asdine/storm/v3"
	"golang.org/x/crypto/bcrypt"

	"github.com/versioneer-tech/package-r/files"
	"github.com/versioneer-tech/package-r/settings"
	"github.com/versioneer-tech/package-r/share"
	"github.com/versioneer-tech/package-r/storage/bolt"
	"github.com/versioneer-tech/package-r/users"
)

func TestPublicShareBypassesGeneratedUserDirBaseRules(t *testing.T) {
	root := t.TempDir()
	writePresignTestFile(t, root, "home/bob/data.txt")

	db, err := storm.Open(filepath.Join(t.TempDir(), "package-r.db"))
	if err != nil {
		t.Fatal(err)
	}
	t.Cleanup(func() {
		if err := db.Close(); err != nil {
			t.Error(err)
		}
	})

	store := bolt.NewStorage(db)

	set := &settings.Settings{
		Key:           []byte("test-key"),
		CreateUserDir: true,
	}
	if err := store.Settings.Save(set); err != nil {
		t.Fatal(err)
	}

	user := &users.User{Username: "alice", Password: "my-password", Scope: "/"}
	set.ApplyUserDefaults(user)
	if err := store.Users.Save(user); err != nil {
		t.Fatal(err)
	}

	if err := store.Share.Save(&share.Link{
		Hash:   "my-share",
		Path:   "/home/bob",
		UserID: user.ID,
	}); err != nil {
		t.Fatal(err)
	}

	handler := handle(publicShareHandler, "/api/public/share/", store, &settings.Server{Root: root})
	req := httptest.NewRequest(http.MethodGet, "http://localhost:8888/api/public/share/my-share/data.txt", http.NoBody)
	recorder := httptest.NewRecorder()

	handler.ServeHTTP(recorder, req)

	if recorder.Code != http.StatusOK {
		t.Fatalf("expected public share to bypass generated user-dir rules, got status %d", recorder.Code)
	}
}

func TestPublicShareReturnsImmutableTextContent(t *testing.T) {
	root, store, user := newPresignTestStorage(t)
	writePresignTestFile(t, root, "files/data.json")
	if err := store.Share.Save(&share.Link{
		Hash:   "my-share",
		Path:   "/files",
		UserID: user.ID,
	}); err != nil {
		t.Fatal(err)
	}

	handler := handle(publicShareHandler, "/api/public/share/", store, &settings.Server{Root: root})
	req := httptest.NewRequest(http.MethodGet, "http://localhost:8888/api/public/share/my-share/data.json", http.NoBody)
	recorder := httptest.NewRecorder()

	handler.ServeHTTP(recorder, req)

	if recorder.Code != http.StatusOK {
		t.Fatalf("expected status 200, got %d", recorder.Code)
	}
	var file struct {
		Type    string `json:"type"`
		Content string `json:"content"`
	}
	if err := json.NewDecoder(recorder.Body).Decode(&file); err != nil {
		t.Fatal(err)
	}
	if file.Type != "textImmutable" {
		t.Fatalf("expected immutable text type, got %q", file.Type)
	}
	if file.Content != "data" {
		t.Fatalf("expected shared file content, got %q", file.Content)
	}
}

func TestPublicSharePresignPathUsesSharedFilesystemPath(t *testing.T) {
	cf := &catalogedFile{
		SharePath: "/bucket/public",
		File:      &files.FileInfo{Path: "/openaerialmap-assets/item/thumbnail.png"},
	}

	got := publicSharePresignPath(cf)
	want := "/bucket/public/openaerialmap-assets/item/thumbnail.png"
	if got != want {
		t.Fatalf("expected public share presign path %q, got %q", want, got)
	}
}

func TestPublicShareSTACBrowserURLUsesRequestSchemeAndBaseURL(t *testing.T) {
	root, store, user := newPresignTestStorage(t)
	writePresignTestFile(t, root, "files/data.txt")
	if err := store.Share.Save(&share.Link{
		Hash:       "my-share",
		Path:       "/files",
		UserID:     user.ID,
		CatalogURL: "catalog.parquet",
	}); err != nil {
		t.Fatal(err)
	}
	set, err := store.Settings.Get()
	if err != nil {
		t.Fatal(err)
	}
	set.STACBrowserURL = "http://localhost:8080/external/"
	if err := store.Settings.Save(set); err != nil {
		t.Fatal(err)
	}

	handler := handle(publicShareHandler, "/api/public/share/", store, &settings.Server{
		Root:    root,
		BaseURL: "/package-r",
	})
	req := httptest.NewRequest(
		http.MethodGet,
		"http://127.0.0.1:8888/api/public/share/my-share/data.txt?preview=true",
		http.NoBody,
	)
	recorder := httptest.NewRecorder()
	handler.ServeHTTP(recorder, req)

	if recorder.Code != http.StatusOK {
		t.Fatalf("expected status 200, got %d", recorder.Code)
	}
	result := recorder.Result()
	defer func() {
		if closeErr := result.Body.Close(); closeErr != nil {
			t.Error(closeErr)
		}
	}()
	var file struct {
		STACBrowserURL string `json:"stacBrowserURL"`
	}
	if err := json.NewDecoder(result.Body).Decode(&file); err != nil {
		t.Fatal(err)
	}
	want := "http://localhost:8080/external/http://127.0.0.1:8888/package-r/api/public/catalog/my-share/"
	if file.STACBrowserURL != want {
		t.Fatalf("expected STAC Browser URL %q, got %q", want, file.STACBrowserURL)
	}
}

func TestPublicShareDirectoriesReturnSTACBrowserURLs(t *testing.T) {
	root, store, user := newPresignTestStorage(t)
	writePresignTestFile(t, root, "files/item/data.txt")
	if err := store.Share.Save(&share.Link{
		Hash:       "my-share",
		Path:       "/files",
		UserID:     user.ID,
		CatalogURL: "catalog.parquet",
	}); err != nil {
		t.Fatal(err)
	}
	set, err := store.Settings.Get()
	if err != nil {
		t.Fatal(err)
	}
	set.STACBrowserURL = "http://localhost:8080/external/"
	if err := store.Settings.Save(set); err != nil {
		t.Fatal(err)
	}

	handler := handle(publicShareHandler, "/api/public/share/", store, &settings.Server{
		Root:    root,
		BaseURL: "/package-r",
	})
	tests := map[string]string{
		"http://127.0.0.1:8888/api/public/share/my-share?preview=true":       "http://localhost:8080/external/http://127.0.0.1:8888/package-r/api/public/catalog/my-share",
		"http://127.0.0.1:8888/api/public/share/my-share/item/?preview=true": "http://localhost:8080/external/http://127.0.0.1:8888/package-r/api/public/catalog/my-share/item/",
	}

	for requestURL, want := range tests {
		t.Run(requestURL, func(t *testing.T) {
			recorder := httptest.NewRecorder()
			handler.ServeHTTP(recorder, httptest.NewRequest(http.MethodGet, requestURL, http.NoBody))
			if recorder.Code != http.StatusOK {
				t.Fatalf("expected status 200, got %d", recorder.Code)
			}
			var file struct {
				STACBrowserURL string `json:"stacBrowserURL"`
			}
			if err := json.NewDecoder(recorder.Body).Decode(&file); err != nil {
				t.Fatal(err)
			}
			if file.STACBrowserURL != want {
				t.Fatalf("expected STAC Browser URL %q, got %q", want, file.STACBrowserURL)
			}
		})
	}
}

func TestPublicShareDoesNotReturnSTACBrowserURLWithoutCatalog(t *testing.T) {
	root, store, user := newPresignTestStorage(t)
	writePresignTestFile(t, root, "files/data.txt")
	if err := store.Share.Save(&share.Link{Hash: "my-share", Path: "/files", UserID: user.ID}); err != nil {
		t.Fatal(err)
	}
	set, err := store.Settings.Get()
	if err != nil {
		t.Fatal(err)
	}
	set.STACBrowserURL = "http://localhost:8080/external/"
	if err := store.Settings.Save(set); err != nil {
		t.Fatal(err)
	}

	handler := handle(publicShareHandler, "/api/public/share/", store, &settings.Server{Root: root})
	req := httptest.NewRequest(
		http.MethodGet,
		"http://127.0.0.1:8888/api/public/share/my-share/data.txt?preview=true",
		http.NoBody,
	)
	recorder := httptest.NewRecorder()
	handler.ServeHTTP(recorder, req)

	if recorder.Code != http.StatusOK {
		t.Fatalf("expected status 200, got %d", recorder.Code)
	}
	result := recorder.Result()
	defer func() {
		if closeErr := result.Body.Close(); closeErr != nil {
			t.Error(closeErr)
		}
	}()
	var file struct {
		STACBrowserURL string `json:"stacBrowserURL"`
	}
	if err := json.NewDecoder(result.Body).Decode(&file); err != nil {
		t.Fatal(err)
	}
	if file.STACBrowserURL != "" {
		t.Fatalf("expected no STAC Browser URL, got %q", file.STACBrowserURL)
	}
}

func TestAuthenticateShareRequest(t *testing.T) {
	t.Parallel()

	passwordHash, err := bcrypt.GenerateFromPassword([]byte("my-password"), bcrypt.MinCost)
	if err != nil {
		t.Fatal(err)
	}
	passwordBcrypt := string(passwordHash)
	testCases := map[string]struct {
		share          *share.Link
		req            *http.Request
		expectedStatus int
	}{
		"Public share, no auth required": {
			share: &share.Link{Hash: "h", UserID: 1},
			req:   newHTTPRequest(t),
		},
		"Private share, no auth provided, 401": {
			share:          &share.Link{Hash: "h", UserID: 1, PasswordHash: passwordBcrypt, Token: "123"},
			req:            newHTTPRequest(t),
			expectedStatus: http.StatusUnauthorized,
		},
		"Private share, empty stored token, 401": {
			share:          &share.Link{Hash: "h", UserID: 1, PasswordHash: passwordBcrypt},
			req:            newHTTPRequest(t),
			expectedStatus: http.StatusUnauthorized,
		},
		"Private share, authentication via token": {
			share: &share.Link{Hash: "h", UserID: 1, PasswordHash: passwordBcrypt, Token: "123"},
			req:   newHTTPRequest(t, func(r *http.Request) { r.URL.RawQuery = "token=123" }),
		},
		"Private share, authentication via invalid token, 401": {
			share:          &share.Link{Hash: "h", UserID: 1, PasswordHash: passwordBcrypt, Token: "123"},
			req:            newHTTPRequest(t, func(r *http.Request) { r.URL.RawQuery = "token=wrong-token" }),
			expectedStatus: http.StatusUnauthorized,
		},
		"Private share, authentication via password": {
			share: &share.Link{Hash: "h", UserID: 1, PasswordHash: passwordBcrypt, Token: "123"},
			req:   newHTTPRequest(t, func(r *http.Request) { r.Header.Set("X-SHARE-PASSWORD", "my-password") }),
		},
		"Private share, authentication via invalid password, 401": {
			share:          &share.Link{Hash: "h", UserID: 1, PasswordHash: passwordBcrypt, Token: "123"},
			req:            newHTTPRequest(t, func(r *http.Request) { r.Header.Set("X-SHARE-PASSWORD", "wrong-password") }),
			expectedStatus: http.StatusUnauthorized,
		},
	}

	for name, tc := range testCases {
		t.Run(name, func(t *testing.T) {
			t.Parallel()
			status, err := authenticateShareRequest(tc.req, tc.share)
			if err != nil {
				t.Fatal(err)
			}
			if status != tc.expectedStatus {
				t.Fatalf("expected status %d, got %d", tc.expectedStatus, status)
			}
		})
	}
}

func TestSharePasswordCacheRejectsInvalidAndChangedPasswords(t *testing.T) {
	t.Parallel()
	hash, err := bcrypt.GenerateFromPassword([]byte("test-password"), bcrypt.MinCost)
	if err != nil {
		t.Fatal(err)
	}
	link := &share.Link{PasswordHash: string(hash), Token: "test-token"}
	cache := newSharePasswordCache()
	authenticate := func(password string, want int) {
		t.Helper()
		request := newHTTPRequest(t, func(r *http.Request) { r.Header.Set("X-SHARE-PASSWORD", password) })
		if status, authErr := cache.authenticate(request, link); status != want || authErr != nil {
			t.Fatalf("authentication status=%d err=%v; want %d", status, authErr, want)
		}
	}
	authenticate("test-password", 0)
	authenticate("wrong-password", http.StatusUnauthorized)
	authenticate("wrong-password", http.StatusUnauthorized)
	hash, err = bcrypt.GenerateFromPassword([]byte("new-password"), bcrypt.MinCost)
	if err != nil {
		t.Fatal(err)
	}
	link.PasswordHash = string(hash)
	authenticate("test-password", http.StatusUnauthorized)
	authenticate("new-password", 0)
}

func newHTTPRequest(t *testing.T, requestModifiers ...func(*http.Request)) *http.Request {
	t.Helper()
	r, err := http.NewRequest(http.MethodGet, "h", http.NoBody)
	if err != nil {
		t.Fatalf("failed to construct request: %v", err)
	}
	for _, modify := range requestModifiers {
		modify(r)
	}
	return r
}
