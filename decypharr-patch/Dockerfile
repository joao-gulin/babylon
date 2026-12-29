# Official Decypharr 2.7.2 with two fixes for TorBox. A download that is "checking" or "stalled" is kept instead of deleted.
# And one that was just added is not deleted because TorBox does not list it yet; Sonarr then reported "Failed to connect to qBittorrent".
# Build: docker compose build decypharr
FROM golang:1.26-alpine AS src
RUN apk add --no-cache git gcc g++ musl-dev fuse-dev
WORKDIR /app
ADD https://github.com/sirrobot01/decypharr.git#v2.7.2 /app
COPY stalled_test.go new_torrent_test.go pkg/debrid/providers/torbox/
COPY new-torrent.patch /
RUN go mod download
# The new tests must fail before the fixes, so we know they check the right thing
RUN ! go test -p 3 -run TestStalledIsStillDownloading ./pkg/debrid/providers/torbox > /tmp/before.txt 2>&1 && grep -q 'stalled (no seeds)' /tmp/before.txt
RUN f=pkg/debrid/providers/torbox/torbox.go && \
    sed -i 's/"moving", "incomplete", "queued":/"moving", "incomplete", "queued", "stalled", "stalledDL", "checking":/' $f && \
    [ "$(grep -c '"queued", "stalled", "stalledDL", "checking":' $f)" = 1 ]

RUN ! go test -p 3 -run TestNewTorrentIsAskedForAgain ./pkg/debrid/providers/torbox > /tmp/before.txt 2>&1 && grep -q 'asked 1 times' /tmp/before.txt
RUN git apply /new-torrent.patch

FROM src AS test
RUN --mount=type=cache,target=/root/.cache/go-build go vet ./pkg/debrid/providers/torbox && go test -p 3 -v ./pkg/debrid/providers/torbox > /tests.txt 2>&1 || { cat /tests.txt; exit 1; }

FROM src AS build
RUN --mount=type=cache,target=/root/.cache/go-build CGO_ENABLED=1 go build -p 3 -trimpath -ldflags="-w -s -X github.com/sirrobot01/decypharr/pkg/version.Version=2.7.2 -X github.com/sirrobot01/decypharr/pkg/version.Channel=babylon-2" -o /decypharr

FROM cy01/blackhole:v2.7.2
COPY --from=test /tests.txt /tests.txt
COPY --from=build /decypharr /usr/bin/decypharr
