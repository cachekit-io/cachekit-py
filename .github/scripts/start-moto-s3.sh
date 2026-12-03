#!/usr/bin/env bash
# Start the CI S3 emulator (moto in server mode) on http://127.0.0.1:5000 as
# container `moto-s3`, storing objects in memory. Point a client at it with
# endpoint_url=http://127.0.0.1:5000 and any credentials: moto checks none.
# The image is pinned by digest, so the registry only carries the bytes: the
# daemon verifies them against the digest wherever they come from. Each
# registry's anonymous quota is per source IP and hosted runners share IPs, so
# the pull walks MOTO_REPOS in order, twice, and uses the first that serves it.
#
#   CI:     bash .github/scripts/start-moto-s3.sh
#   Local:  bash .github/scripts/start-moto-s3.sh   (needs docker and a free port 5000)
#   Test:   put a stub `docker` first on PATH; MOTO_DIGEST / MOTO_REPOS override the pin.
set -u

# motoserver/moto 5.2.6 multi-arch index, resolved 2026-12-03.
# Every registry listed serves this digest. Renovate does not bump it.
MOTO_DIGEST=${MOTO_DIGEST:-sha256:344e076f31ad1f5ff1ec4492f741e7d42911d1c7a1ef9b1590f56c340b968513}
MOTO_REPOS=${MOTO_REPOS:-mirror.gcr.io/motoserver/moto ghcr.io/getmoto/motoserver docker.io/motoserver/moto}

image=
for round in 1 2; do
  for repo in $MOTO_REPOS; do
    if timeout 120 docker pull "$repo@$MOTO_DIGEST"; then image=$repo@$MOTO_DIGEST; break 2; fi
  done
  [ "$round" = 1 ] && sleep 15
done
[ -n "$image" ] || { echo "::error::no registry served moto@${MOTO_DIGEST} (tried: ${MOTO_REPOS})"; exit 1; }

docker run -d --name moto-s3 -p 5000:5000 "$image" || exit 1

# Ready when the server answers its own API on the published port. The 30s
# deadline covers the probes too, so a server that never comes up, or accepts
# but never answers, fails this step instead of hanging the job.
deadline=$((SECONDS + 30))
while [ "$SECONDS" -lt "$deadline" ]; do
  if curl --silent --fail --max-time 2 --output /dev/null http://127.0.0.1:5000/moto-api/; then
    exit 0
  fi
  sleep 1
done
echo "::error::moto did not answer on 127.0.0.1:5000 within 30s"
docker logs moto-s3
exit 1
