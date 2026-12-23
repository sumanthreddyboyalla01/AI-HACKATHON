FROM postgres:19-alpine3.24
# Preserve the entrypoint's user switch using Alpine's native privilege dropper.
RUN apk upgrade --no-cache && apk add --no-cache su-exec && \
    grep -q 'exec gosu postgres' /usr/local/bin/docker-entrypoint.sh && \
    sed -i 's/exec gosu postgres/exec su-exec postgres/' /usr/local/bin/docker-entrypoint.sh && \
    rm /usr/local/bin/gosu && su-exec postgres id -u
