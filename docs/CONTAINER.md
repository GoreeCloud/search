# Web page in a container

| Document control | Value |
| --- | --- |
| Authority | GoreeCloud founder |
| Status | Active development candidate; not released |
| Internal document revision | rev.2 |
| External document version | 1.0.0 (internal documentation edition) |
| Last edited | 2026-12-26T23:31:30Z |
| Format | UTF-8 Markdown |

The [web page](WEB-PAGE.md) can run in a container instead of the service that `gc-search site on` makes. Everything else stays outside: the installed command, crawls and scheduled updates. The page only reads and writes the same files.

## Start
Set the page up as described in [Web page](WEB-PAGE.md), but do not run `gc-search site on`. From a clone at the revision you trust:
```sh
cp deploy/.env.example deploy/.env
chmod 600 deploy/.env
docker compose -f deploy/compose.yaml build
docker compose -f deploy/compose.yaml up -d --wait
```
Fill in `deploy/.env` first. `SEARCH_REVISION` names the image, so use the commit you have checked out; the earlier image then stays available. The folders must exist and belong to `SEARCH_USER`. Settings must name the usual collections folder or none.

## What it may do
- It opens no port. It listens on the private file socket only, and the web server in front reaches it there.
- It runs as your user without any privileges. Its own files cannot be changed, and it sees four of your folders: the socket, the settings, which it can only read, the collections, and the state of Search.
- Memory, processes and logs are limited. It logs no requests.
- The base image is fixed by its digest, and packages by their hashes. Rebuild with a newer digest to get security updates. The package installer is removed after the build.

`SEARCH_NETWORK=host` is for a web search service that accepts requests from this computer only. The page still opens no port then, but the container no longer has a network of its own.

## Websites that people choose
`gc-search jobs on` leaves a mark that the page in the container can see. If crawls were already on before this version, run it once more.

## Change over, and go back
Only one of the two can serve a socket; the second refuses to start.
```sh
gc-search site off && docker compose -f deploy/compose.yaml up -d --wait
docker compose -f deploy/compose.yaml down
```
After `down`, `gc-search site on` with its options brings the service back. `gc-search site person` works with both and needs no restart.
