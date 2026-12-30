FROM alpine:3.21

RUN apk add --no-cache bash ca-certificates tmux ttyd tini \
    && addgroup -S -g 10001 terminal \
    && adduser -S -D -H -u 10001 -G terminal -h /home/terminal -s /bin/bash terminal \
    && mkdir -p /home/terminal /workspace \
    && chown -R terminal:terminal /home/terminal /workspace

COPY --chown=root:root entrypoint.sh /usr/local/bin/bobsave-terminal-entrypoint
COPY --chown=root:root tmux.conf /etc/tmux.conf
RUN chmod 0555 /usr/local/bin/bobsave-terminal-entrypoint \
    && chmod 0444 /etc/tmux.conf

USER 10001:10001
WORKDIR /workspace
EXPOSE 7681

ENTRYPOINT ["/sbin/tini", "--", "/usr/local/bin/bobsave-terminal-entrypoint"]
