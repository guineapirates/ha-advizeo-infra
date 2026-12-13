"""Constants for the Advizeo Infra integration."""

DOMAIN = "advizeo_infra"

PORTAL_ORIGIN = "https://infra.advizeo.app"
PORTAL_LOGIN_URL = f"{PORTAL_ORIGIN}/auth/login"
API_BASE_URL = "https://api.infra.advizeo.app"

CONF_ACCOUNT_ID = "account_id"
CONF_SCAN_INTERVAL = "scan_interval"
CONF_IMPORT_HISTORY = "import_history"
CONF_SMART_POLLING = "smart_polling"

DEFAULT_SCAN_INTERVAL_HOURS = 6
MIN_SCAN_INTERVAL_HOURS = 1
MAX_SCAN_INTERVAL_HOURS = 24
DEFAULT_RECENT_DAYS = 60
DEFAULT_SMART_POLLING = True

SMART_POLLING_BUFFER_MINUTES = 15
SMART_POLLING_MIN_MINUTES = 15
SMART_POLLING_RETRY_MINUTES = 30
SMART_POLLING_OVERDUE_WINDOW_HOURS = 2
SMART_POLLING_MAX_HOURS = 26

SERVICE_IMPORT_HISTORY = "import_history"
ATTR_ENTRY_ID = "entry_id"
ATTR_FORCE = "force"

ATTR_METER_ID = "meter_id"
ATTR_METER_POINT_ID = "meter_point_id"
ATTR_SERIAL_NUMBER = "serial_number"
ATTR_CATEGORY = "category"
ATTR_LAST_MEASUREMENT = "last_measurement"
ATTR_ONLINE_STATUS = "online_status"
ATTR_REMARK = "remark"
ATTR_LOCATION = "location"
ATTR_RSSI = "rssi"
ATTR_LAST_RESPONSE_AT = "last_response_at"
ATTR_LOST_FRAMES = "lost_frames"
ATTR_TRANSMITTED_FRAMES = "transmitted_frames"
ATTR_SAVED_FRAMES = "saved_frames"
ATTR_MIVD = "mivd"
