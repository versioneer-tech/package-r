FROM debian:trixie-slim@sha256:8aa5a7bf5a1955bddbe7d74fcdd0b91ab30e74362a8b73af672b0481b35b44a0 AS accounts

RUN if ! getent group 100 >/dev/null; then groupadd --gid 100 package-r; fi \
 && useradd --uid 1000 --gid 100 --home-dir /home/package-r --no-create-home --shell /usr/sbin/nologin package-r \
 && mkdir -p /home/package-r \
 && chown -R 1000:100 /home/package-r

# Use Debian's security fixes until the runtime base includes them.
RUN apt-get update \
 && apt-get install --yes --no-install-recommends libzstd1 libssl3t64 openssl-provider-legacy \
 && for package in libssl3t64 openssl-provider-legacy; do \
      dpkg --compare-versions "$(dpkg-query --show --showformat='${Version}' "$package")" ge '3.5.10-1~deb13u1' || exit 1; \
    done \
 && rm -rf /var/lib/apt/lists/* \
 && mkdir -p /runtime-inventory \
 && for package in libzstd1:amd64 libssl3t64:amd64 openssl-provider-legacy; do \
      dpkg-query --status "$package" > "/runtime-inventory/${package%%:*}" \
      && cp "/var/lib/dpkg/info/$package.md5sums" "/runtime-inventory/${package%%:*}.md5sums" || exit 1; \
    done

FROM gcr.io/distroless/cc-debian13:nonroot@sha256:147226966a55b5d45e282d5c504872f2b0abcc2ef2a3a7eba44f8e175f872bdd

COPY --from=accounts /usr/lib/x86_64-linux-gnu/libzstd.so.1* /usr/lib/x86_64-linux-gnu/
COPY --from=accounts /usr/share/doc/libzstd1/ /usr/share/doc/libzstd1/
COPY --from=accounts /usr/lib/x86_64-linux-gnu/libssl.so.3 /usr/lib/x86_64-linux-gnu/libcrypto.so.3 /usr/lib/x86_64-linux-gnu/
COPY --from=accounts /usr/lib/x86_64-linux-gnu/engines-3/ /usr/lib/x86_64-linux-gnu/engines-3/
COPY --from=accounts /usr/lib/x86_64-linux-gnu/ossl-modules/ /usr/lib/x86_64-linux-gnu/ossl-modules/
COPY --from=accounts /usr/share/doc/libssl3t64/ /usr/share/doc/libssl3t64/
COPY --from=accounts /usr/share/doc/openssl-provider-legacy/ /usr/share/doc/openssl-provider-legacy/
COPY --from=accounts /runtime-inventory/ /var/lib/dpkg/status.d/
COPY --from=accounts /etc/passwd /etc/group /etc/
COPY --from=accounts --chown=1000:100 /home/package-r /home/package-r
COPY --chmod=755 package-r /package-r

ENV HOME=/home/package-r
ENV PACKAGE_R_DATABASE=/tmp/package-r.db
ENV PACKAGE_R_ROOT=/
ENV PACKAGE_R_PORT=8888

HEALTHCHECK --start-period=2s --interval=5s --timeout=3s CMD ["/package-r", "healthcheck"]

USER 1000:100

ENTRYPOINT ["/package-r"]

EXPOSE 8888
