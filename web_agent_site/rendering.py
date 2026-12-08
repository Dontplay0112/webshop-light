"""Flask application with the URL escaping used by the WebShop HTML observations."""

from urllib.parse import quote, urlsplit, urlunsplit

from flask import Flask


class WebShopFlask(Flask):
    def url_for(self, endpoint, **values):
        url = urlsplit(super().url_for(endpoint, **values))
        # Werkzeug 3 leaves more punctuation literal than 2.1 did. Preserve existing
        # percent escapes, structural separators and the original RFC 3986 safe sets.
        path = quote(url.path, safe="%/:$!'()*+,;")
        query = quote(url.query, safe="%&=+$!'()*,;")
        return urlunsplit((url.scheme, url.netloc, path, query, url.fragment))

    def redirect(self, location, code=302):
        response = super().redirect(location, code)
        # HTML escaping in Werkzeug's redirect page changed in the same upgrade.
        body = response.get_data().replace(b"&#39;", b"&#x27;").replace(b"&#34;", b"&quot;")
        response.set_data(body)
        return response
