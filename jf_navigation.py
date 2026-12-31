"""Network boundary shared by native launchers."""
import re
import urllib.request
from urllib.parse import urlsplit
import webbrowser


mac_origin = None


def local_address(text):
    if not isinstance(text, str):
        return None
    match = re.fullmatch(r'http://127\.0\.0\.1:([1-9][0-9]{0,4})', text)
    return text if match and int(match[1]) <= 65535 else None


class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *args):
        return None


def local_opener():
    return urllib.request.build_opener(urllib.request.ProxyHandler({}), NoRedirect())


def allow_navigation(origin, uri, external=False):
    if not local_address(origin) or not isinstance(uri, str) or re.search(r'[\x00-\x20\\]', uri):
        return False
    if uri == origin or uri.startswith((origin + '/', origin + '?', 'blob:' + origin + '/')):
        return True
    if external:
        try:
            url = urlsplit(uri)
            if (url.scheme == 'https' and url.netloc == 'github.com' and
                    url.path.split('/')[:3] in (['', 'falezor', 'Jellyfin-Database-editor'],
                                              ['', 'falezor', 'cockpit-jellyfin-db-editor'])):
                webbrowser.open(uri)
        except (ValueError, OSError):
            pass
    return False
