#!/usr/bin/env bash
# No host ports, volumes or external networking.
set -euo pipefail
image=${1:-banjeol:024cf2f51}
id=$(docker run -d --rm --network none --read-only --cap-drop=ALL \
        --security-opt=no-new-privileges --tmpfs /tmp:rw,nosuid,nodev,size=64m "$image")
trap 'docker stop -t 5 "$id" >/dev/null || true' EXIT
cli() { docker exec "$id" redis-cli --raw "$@"; }
for n in $(seq 1 50); do
    if [[ $(cli ping 2>/dev/null) == PONG ]]; then break; fi
    sleep 0.1
done
[[ $(cli ping) == PONG ]]
docker exec "$id" redis-server -v
cli MODULE LIST
cli CONFIG GET 'search-ko-*'
status() { cli INFO search_ko | tr -d '\r'; }
before=$(status)
echo "$before"
grep -qx 'search_ko_loaded:0' <<< "$before"
grep -qx 'search_ko_load_count:0' <<< "$before"
[[ $(cli FT.CREATE en PREFIX 1 'en:' LANGUAGE english SCHEMA t TEXT) == OK ]]
grep -qx 'search_ko_loaded:0' <<< "$(status)"
[[ $(cli FT.CREATE idx ON HASH PREFIX 1 'd:' LANGUAGE ko SKIPINITIALSCAN SCHEMA body TEXT) == OK ]]
cli HSET d:1 body '학생이 한국어를 공부했다'
cli HSET d:2 body '공부방'
cli HSET d:3 body '한국어 공부를 시작했다'
cli HSET d:4 body '주문하고 결제했습니다'
for q in 공부 공부하다 공부했다; do
    keys=$(cli FT.SEARCH idx "$q" LANGUAGE ko NOCONTENT DIALECT 2)
    n=$(cli FT.AGGREGATE idx "$q" LANGUAGE korean GROUPBY 0 REDUCE COUNT 0 AS n DIALECT 2)
    echo "$q $(echo "$keys" | tr '\n' ' ') / $(echo "$n" | tr '\n' ' ')"
    [[ $(echo "$keys"|tail -n +2|sort) == $'d:1\nd:3' ]]
    [[ $(echo "$n"|tail -1) == 2 ]]
done
[[ $(cli FT.SEARCH idx '결제' NOCONTENT DIALECT 2) == $'1\nd:4' ]]
[[ $(cli FT.SEARCH idx '공부' VERBATIM NOCONTENT DIALECT 2) == 0 ]]
cli FT.SEARCH idx '공부' HIGHLIGHT DIALECT 2
cli HSET d:5 body '서울·부산' >/dev/null
[[ $(cli FT.SEARCH idx '서울 — 부산' NOCONTENT DIALECT 2) == $'1\nd:5' ]]
[[ $(cli FT.AGGREGATE idx '서울 — 부산' GROUPBY 0 REDUCE COUNT 0 AS n DIALECT 2 | tail -1) == 1 ]]
after=$(status)
grep -qx 'search_ko_tokenizer_version:2' <<< "$after"
echo "$after"
grep -qx 'search_ko_loaded:1' <<< "$after"
grep -qx 'search_ko_load_count:1' <<< "$after"
grep -qx 'search_ko_load_failures:0' <<< "$after"
# Optional profile check also covers the five keys shared by both releases.
if [[ -n ${2:-} ]]; then
    case "$2" in
        bundled) entries=128675; customers=1 ;;
        lite) entries=8183; customers=0 ;;
        *) echo 'Expected bundled or lite' >&2; exit 1 ;;
    esac
    grep -qx "search_ko_dictionary_entries:$entries" <<< "$after"
    cli HSET d:6 body '먹지 빨리 연구가를' >/dev/null
    cli HSET d:7 body '연구가가 고객이' >/dev/null
    for q in 먹다 빨리; do
        [[ $(cli FT.SEARCH idx "$q" NOCONTENT DIALECT 2) == $'1\nd:6' ]]
    done
    [[ $(cli FT.SEARCH idx 연구가 NOCONTENT DIALECT 2 | tail -n +2 | sort) == $'d:6\nd:7' ]]
    [[ $(cli FT.AGGREGATE idx 연구가 GROUPBY 0 REDUCE COUNT 0 AS n DIALECT 2 | tail -1) == 2 ]]
    [[ $(cli FT.SEARCH idx 고객 NOCONTENT DIALECT 2 | head -1) == "$customers" ]]
    echo "Profile $2 passed ($entries keys)"
fi
echo 'Docker smoke passed'
