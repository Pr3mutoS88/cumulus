# The only place name and ID are defined; packaging/build.sh reads them from here.
APP_ID = "io.github.cumulus.Cumulus"
APP_NAME = "Cumulus"
APP_SLUG = "cumulus"  # package, command and folder name
APP_VERSION = "1.0.3"
AUTHOR = "Maximilian Baumbach"
COPYRIGHT_YEAR = "2026"
WEBSITE = "https://pr3mutos88.github.io/cumulus/"
ISSUE_URL = "https://github.com/Pr3mutoS88/cumulus/issues"

HOME_URL = "https://www.icloud.com"
SETUP_URL = "https://setup.icloud.com/setup/ws/1"

# Quick links in the tray menu: (key, path on icloud.com). Labels: app.app_label.
ICLOUD_APPS = (
    ("photos", "/photos/"),
    ("iclouddrive", "/iclouddrive/"),
    ("mail", "/mail/"),
    ("notes", "/notes/"),
    ("calendar", "/calendar/"),
)

# Same values icloud.com sends; Apple has accepted older ones for years.
CLIENT_PARAMS = {
    "clientBuildNumber": "2534Project66",
    "clientMasteringNumber": "2534B22",
}

# Apple-owned domains (and their subdomains) the embedded login view may load
# anything from, over HTTPS only. Every other host is blocked, for page
# navigations as well as scripts, images, XHR and WebSockets.
ALLOWED_LOGIN_HOSTS = (
    "icloud.com", "apple.com", "cdn-apple.com", "apple-cloudkit.com",
    "icloud-content.com", "mzstatic.com",
)

# Apple-owned domains the Python client may send session cookies to.
ALLOWED_API_HOSTS = ("icloud.com", "apple.com", "apple-cloudkit.com", "icloud-content.com")
