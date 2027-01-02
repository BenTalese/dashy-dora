"""Which `X-Forwarded-*` hops the API trusts.

`DORA_TRUSTED_PROXY_HOPS` is the operator's count of proxies in front of Dora,
and everywhere but the container it is the whole answer.

In the container our own nginx adds one more: it proxies `/api/` over loopback
and appends the address it saw to `X-Forwarded-For`. `startup.sh` says so with
`DORA_CONTAINER_NGINX`, and only then does a loopback request get the extra
entry. Without that flag a loopback request is just a proxy on the same machine,
already in the operator's count: trusting one more entry there would take the
address the client wrote itself. nginx passes `X-Forwarded-Proto` and
`X-Forwarded-Host` through unchanged, so those keep the configured count.
"""
from werkzeug.middleware.proxy_fix import ProxyFix

from dora_api.infrastructure.profile import env_flag

_LOOPBACK = frozenset({"127.0.0.1", "::1"})


class TrustedProxyHops:
    def __init__(self, app, hops: int):
        self._direct = ProxyFix(app, x_for=hops, x_proto=hops, x_host=hops) if hops else app
        self._via_container_nginx = (
            ProxyFix(app, x_for=hops + 1, x_proto=hops, x_host=hops)
            if env_flag("DORA_CONTAINER_NGINX") else None
        )

    def __call__(self, environ, start_response):
        if self._via_container_nginx is not None and environ.get("REMOTE_ADDR") in _LOOPBACK:
            return self._via_container_nginx(environ, start_response)
        return self._direct(environ, start_response)
