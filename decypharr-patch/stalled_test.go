package torbox

import (
	"testing"

	"github.com/sirrobot01/decypharr/pkg/debrid/types"
)

func TestStalledIsStillDownloading(t *testing.T) {
	tb := &Torbox{}
	for _, s := range []string{"stalled (no seeds)", "stalled", "stalledDL", "checking"} {
		if got := tb.getTorboxStatus(s, false); got != types.TorrentStatusDownloading {
			t.Errorf("%q: got %v", s, got)
		}
	}
	for _, s := range []string{"error", "failed", "missingFiles"} {
		if got := tb.getTorboxStatus(s, false); got != types.TorrentStatusError {
			t.Errorf("%q must stay an error, got %v", s, got)
		}
	}
}
