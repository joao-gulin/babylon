#!/bin/bash
# Check that no personal data or media would be published: looks at every file git would include. Exit code 1 when something is found.
cd "$(dirname "$(realpath "$0")")/.." || exit 1
bad=0; say() { echo "FOUND $1:"; echo "$2" | cut -c1-160; bad=1; }
files=$(git ls-files -co --exclude-standard) || exit 1
r=$(echo "$files" | grep -iE '\.(mp4|mkv|mov|webm|avi|wav|mp3|flac|zst|ttf|otf|db|sqlite)$|^(config|cache|commercials|backups|assets)/|(^|/)\.env$'); [ -n "$r" ] && say "private or media files" "$r"
r=$(echo "$files" | tr '\n' '\0' | xargs -0 grep -nIE "/home/$USER|192\.168\.[0-9]+\.[0-9]+" -- 2>/dev/null | grep -vE '192\.168\.1\.0/24'); [ -n "$r" ] && say "home paths or addresses" "$r"
r=$(echo "$files" | tr '\n' '\0' | xargs -0 du -k 2>/dev/null | awk '$1>1024'); [ -n "$r" ] && say "files over 1 MB" "$r"
# Compare with your real secrets, without printing them
secrets=$({ sed -n 's/^[A-Z_]*\(KEY\|TOKEN\|PASS\)[A-Z_]*=//p' .env; jq -r 'to_entries[]|select(.key|endswith("_user")|not)|.value|strings' config/logins.json; sed -n 's/.*<ApiKey>\(.*\)<.*/\1/p' config/*/config.xml; } 2>/dev/null | awk 'length>7')
[ -n "$secrets" ] && r=$(echo "$files" | tr '\n' '\0' | xargs -0 grep -lIF -f <(echo "$secrets") -- 2>/dev/null) && say "a real key or password in" "$r"
# Words of your own that must not appear, one pattern per line in config/private-words.txt
if [ -s config/private-words.txt ]; then
  r=$(echo "$files" | grep -iE -f config/private-words.txt; echo "$files" | tr '\n' '\0' | xargs -0 grep -nIiE -f config/private-words.txt -- 2>/dev/null); [ -n "$r" ] && say "private words" "$r"
fi
[ $bad = 0 ] && echo "OK: $(echo "$files" | wc -l) files, nothing private found"
exit $bad
