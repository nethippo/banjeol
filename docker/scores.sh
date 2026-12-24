#!/usr/bin/env bash
set -euo pipefail
id=$(docker run -d --rm --network none --read-only --cap-drop=ALL \
      --security-opt=no-new-privileges --tmpfs /tmp:rw,nosuid,nodev,size=64m "${1:-banjeol:024cf2f51}")
trap 'docker stop -t 5 "$id" >/dev/null || true' EXIT
cli() { docker exec "$id" redis-cli --raw "$@"; }
for n in $(seq 1 50); do
    if [[ $(cli ping 2>/dev/null) == PONG ]]; then break; fi
    sleep 0.1
done
[[ $(cli ping) == PONG ]]
[[ $(cli FT.CREATE i ON HASH PREFIX 1 'd:' LANGUAGE ko STOPWORDS 0 SKIPINITIALSCAN SCHEMA t TEXT) == OK ]]
for x in 공부 공부하다 공부했다 공부합니다 공부방; do
    cli HSET "d:$x" t "$x" >/dev/null
done
for x in 공부 공부하다 공부했다; do
    echo "default $x"
    cli FT.SEARCH i "$x" WITHSCORES NOCONTENT DIALECT 2
    echo "DISMAX $x"
    cli FT.SEARCH i "$x" SCORER DISMAX WITHSCORES NOCONTENT DIALECT 2
    echo "aggregate $x"
    cli FT.AGGREGATE i "$x" GROUPBY 0 REDUCE COUNT 0 AS n DIALECT 2
done
