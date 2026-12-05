#!/usr/bin/env bash
# The NMA and vcluster bootstrap follows the Apache Hop integration setup.
# https://github.com/apache/hop/pull/8050
set -euo pipefail

bin=/opt/vertica/bin
certs=/opt/vertica/config/https_certs
node=127.0.0.1
database=${VERTICA_DATABASE:?}
password=${VERTICA_ADMIN_PASSWORD:?}

if ! getent passwd dbadmin >/dev/null; then
    groupadd --gid 995 verticadba
    useradd --uid 997 --gid 995 --create-home --shell /bin/bash dbadmin
fi
install -d -o dbadmin -g verticadba /data /opt/vertica/log /vertica/tmp
chown -R dbadmin:verticadba /opt/vertica/config

as_dbadmin() {
    runuser -u dbadmin -- "$@"
}

if [[ ! -s $certs/dbadmin.key ]]; then
    (
        cd "$certs"
        as_dbadmin "$bin/gen_httpstls_json.sh"
        as_dbadmin cp rootca_cert.pem rootca.pem
        as_dbadmin cp nma_cert.pem vertica_https.pem
        as_dbadmin cp nma_key.pem vertica_https.key
        as_dbadmin cp dbadmin_cert.pem dbadmin.pem
        as_dbadmin cp dbadmin_key.pem dbadmin.key
    )
fi

as_dbadmin "$bin/node_management_agent" &
agent_pid=$!
for attempt in {1..30}; do
    if ( : >/dev/tcp/127.0.0.1/5554 ) 2>/dev/null; then
        break
    fi
    kill -0 "$agent_pid"
    sleep 1
done
if ! ( : >/dev/tcp/127.0.0.1/5554 ) 2>/dev/null; then
    echo 'Vertica node management agent did not open port 5554.' >&2
    exit 1
fi

shutdown() {
    as_dbadmin "$bin/vcluster" stop_db --db-name "$database" --hosts "$node" --password "$password"
    exit 0
}
trap shutdown TERM INT

if [[ -d /data/$database ]]; then
    as_dbadmin "$bin/vcluster" start_db --db-name "$database" --hosts "$node" \
        --catalog-path /data --password "$password"
else
    as_dbadmin "$bin/vcluster" create_db --db-name "$database" --hosts "$node" \
        --catalog-path /data --data-path /data --password "$password" --skip-package-install \
        --config-param "HttpServerConf=$certs/httpstls.json"
fi

while kill -0 "$agent_pid" && pgrep -u dbadmin -x vertica >/dev/null; do
    sleep 2 &
    wait "$!"
done
echo 'Vertica or its node management agent stopped unexpectedly.' >&2
exit 1
