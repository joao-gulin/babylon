package torbox

import (
	"fmt"
	"net/http"
	"net/http/httptest"
	"testing"
	"time"

	"github.com/sirrobot01/decypharr/internal/config"
	"github.com/sirrobot01/decypharr/pkg/debrid/types"
)

// TorBox answers 404 for a torrent that was added a moment ago
func TestNewTorrentIsAskedForAgain(t *testing.T) {
	config.SetConfigPath(t.TempDir())
	for _, c := range []struct {
		added time.Time
		asked int
		found bool
	}{{time.Now(), 2, true}, {time.Now().Add(-time.Hour), 1, false}} {
		asked := 0
		server := httptest.NewServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
			asked++
			w.Header().Set("Content-Type", "application/json")
			if r.URL.Query().Get("bypass_cache") != "true" {
				w.WriteHeader(http.StatusNotFound)
				_, _ = fmt.Fprint(w, `{"success":false,"error":"DATABASE_ERROR","data":null}`)
				return
			}
			_, _ = fmt.Fprint(w, `{"success":true,"data":{"id":17,"name":"Release","size":100,"download_state":"downloading","created_at":"2026-01-02T03:04:05Z","files":[]}}`)
		}))
		torrent := &types.Torrent{Id: "17", Added: c.added, DownloadUncached: true}
		_, err := testTorbox(server.URL).CheckStatus(torrent)
		server.Close()
		if (err == nil) != c.found || asked != c.asked {
			t.Errorf("added %s ago: asked %d times, error %v", time.Since(c.added).Round(time.Second), asked, err)
		}
	}
}
