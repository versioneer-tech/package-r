package http

import (
	"encoding/json"
	"net/http"
	"net/http/httptest"
	"strings"
	"testing"

	"github.com/versioneer-tech/package-r/settings"
	"github.com/versioneer-tech/package-r/share"
	"github.com/versioneer-tech/package-r/users"
)

func TestConfiguredShareGetsReturnsSafeLinksForUserScope(t *testing.T) {
	root, store, user := newPresignTestStorage(t)
	user.Scope = "/team/alice"
	if err := store.Users.Update(user, "Scope"); err != nil {
		t.Fatal(err)
	}
	if err := store.Share.Save(&share.Link{
		Hash:        "test-share",
		Path:        "/public",
		UserID:      user.ID,
		Description: "configured share",
		CatalogURL:  "/public/catalog.parquet",
		AssetMappings: []share.CatalogAssetMapping{{
			From: "s3://data/",
			To:   ".",
		}},
		PasswordHash: "must-not-be-returned",
		Token:        "must-not-be-returned",
	}); err != nil {
		t.Fatal(err)
	}
	other := &users.User{Username: "bob", Password: "test-password", Scope: "/team/other"}
	if err := store.Users.Save(other); err != nil {
		t.Fatal(err)
	}
	if err := store.Share.Save(&share.Link{
		Hash:   "other-share",
		Path:   "/public",
		UserID: other.ID,
	}); err != nil {
		t.Fatal(err)
	}

	token := newTestAuthToken(t, store, user)
	handler := handle(configuredShareGetsHandler, "/api/shares", store, &settings.Server{Root: root})
	req := httptest.NewRequest(http.MethodGet, "http://localhost:8888/api/shares", http.NoBody)
	req.Header.Set("X-Auth", token)
	recorder := httptest.NewRecorder()

	handler.ServeHTTP(recorder, req)

	if recorder.Code != http.StatusOK {
		t.Fatalf("expected status 200, got %d", recorder.Code)
	}
	if strings.Contains(recorder.Body.String(), "must-not-be-returned") {
		t.Fatal("read-only share response exposed a secret field")
	}

	var links []configuredShare
	if err := json.NewDecoder(recorder.Body).Decode(&links); err != nil {
		t.Fatal(err)
	}
	if len(links) != 1 {
		t.Fatalf("expected one configured share, got %d", len(links))
	}
	if links[0].Hash != "test-share" || links[0].URL != "/share/test-share/" {
		t.Fatalf("unexpected configured share: %#v", links[0])
	}
	if links[0].Source != root || links[0].Path != "/public" ||
		links[0].Catalog != "/public/catalog.parquet" ||
		len(links[0].AssetMappings) != 1 || !links[0].PasswordProtected {
		t.Fatalf("configured share fields are missing: %#v", links[0])
	}
	writePresignTestFile(t, root, "team/alice/public/data.txt")
	linker := &recordingPublicLinkStore{Store: store.Users, url: "https://objects.example.invalid/data.txt"}
	store.Users = linker
	public := handle(publicShareHandler, "/api/public/share/", store, &settings.Server{Root: root})
	request := httptest.NewRequest(http.MethodGet,
		"http://localhost:8888/api/public/share/test-share/data.txt?presign=true&token=must-not-be-returned", http.NoBody)
	response := httptest.NewRecorder()
	public.ServeHTTP(response, request)
	if response.Code != http.StatusOK || linker.userScope != "/team/alice" || linker.name != "/public/data.txt" {
		t.Fatalf("share did not resolve within its owner's scope: %d, %q, %q",
			response.Code, linker.userScope, linker.name)
	}
}

func TestConfiguredSharesForUserAppliesRules(t *testing.T) {
	links := []*share.Link{
		{Hash: "allowed", Path: "/team/alice/public"},
		{Hash: "denied", Path: "/team/alice/private"},
	}

	configured := configuredSharesForUser(links, "my-bucket", "/team/alice", func(requestPath string) bool {
		return requestPath != "/private"
	})
	if len(configured) != 1 || configured[0].Hash != "allowed" {
		t.Fatalf("unexpected configured shares: %#v", configured)
	}
}
