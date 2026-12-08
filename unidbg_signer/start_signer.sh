#!/usr/bin/env bash
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
export TKPD_SIGNER_HOME="${TKPD_SIGNER_HOME:-$SCRIPT_DIR}"

mkdir -p "$SCRIPT_DIR/runner/target/classes"
if [ ! -f "$SCRIPT_DIR/runner/target/classes/tkpd/SignerServer.class" ]; then
  javac --release 17 -encoding UTF-8 -cp "$SCRIPT_DIR/jars/*" -d "$SCRIPT_DIR/runner/target/classes" \
    "$SCRIPT_DIR"/runner/src/main/java/tkpd/*.java
fi

cd "$SCRIPT_DIR/runner"
exec java -Xmx1024m \
  -Dtkpd.signer.home="$SCRIPT_DIR" \
  -Djdk.http.auth.tunneling.disabledSchemes="" \
  -Djdk.http.auth.proxying.disabledSchemes="" \
  -cp "target/classes:$SCRIPT_DIR/jars/*" \
  tkpd.SignerServer
