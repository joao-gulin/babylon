# Official Decypharr 2.7.2 with one fix: a TorBox download that is "checking" or "stalled" is kept instead of deleted.
# Build: docker build -t tv-decypharr:2.7.2-stalled ./decypharr-patch
FROM golang:1.26-alpine AS src
RUN apk add --no-cache git gcc g++ musl-dev fuse-dev
WORKDIR /app
ADD https://github.com/sirrobot01/decypharr.git#v2.7.2 /app
COPY stalled_test.go pkg/debrid/providers/torbox/stalled_test.go
RUN go mod download
# The new test must fail before the fix, so we know it checks the right thing
RUN ! go test -p 3 -run TestStalledIsStillDownloading ./pkg/debrid/providers/torbox > /tmp/before.txt 2>&1 && grep -q 'stalled (no seeds)' /tmp/before.txt
RUN f=pkg/debrid/providers/torbox/torbox.go && \
    sed -i 's/"moving", "incomplete", "queued":/"moving", "incomplete", "queued", "stalled", "stalledDL", "checking":/' $f && \
    [ "$(grep -c '"queued", "stalled", "stalledDL", "checking":' $f)" = 1 ]

FROM src AS test
RUN --mount=type=cache,target=/root/.cache/go-build go vet ./pkg/debrid/providers/torbox && go test -p 3 -v ./pkg/debrid/providers/torbox > /tests.txt 2>&1 || { cat /tests.txt; exit 1; }

FROM src AS build
RUN --mount=type=cache,target=/root/.cache/go-build CGO_ENABLED=1 go build -p 3 -trimpath -ldflags="-w -s -X github.com/sirrobot01/decypharr/pkg/version.Version=2.7.2 -X github.com/sirrobot01/decypharr/pkg/version.Channel=stalled-fix" -o /decypharr

FROM cy01/blackhole:v2.7.2
COPY --from=test /tests.txt /tests.txt
COPY --from=build /decypharr /usr/bin/decypharr
