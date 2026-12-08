import os

def get_mode():
    return os.environ.get('CAMPSITE_FINDER_MODE', 'aws').lower()

def get_local_data_dir():
    return os.environ.get('CAMPSITE_FINDER_LOCAL_DATA', 'data')

def get_s3_bucket():
    return os.environ.get('CAMPSITE_FINDER_S3_BUCKET', 'campsite-finder-data')

def get_secret_key():
    """
    Signing key for per-config access tokens (app/access_tokens.py) and the
    Flask app's own SECRET_KEY. Required — no silent default, since a
    predictable key would make the "edit this alert with no login" links
    forgeable.
    """
    key = os.environ.get('CAMPSITE_FINDER_SECRET_KEY')
    if not key:
        raise ValueError("CAMPSITE_FINDER_SECRET_KEY environment variable must be set")
    return key

def get_notification_cooldown_minutes():
    """
    Minimum minutes before the same site can trigger a repeat "newly
    available" email. Kept below recreation.gov's 15-minute cart hold, so a
    site that someone carts and then abandons is announced again, while a
    site flickering between consecutive checks is not.
    """
    return float(os.environ.get('CAMPSITE_FINDER_NOTIFICATION_COOLDOWN_MINUTES', 10))

def get_notification_bcc():
    """
    Address BCC'd on every outgoing email, as a standing record of what the
    app sends. None (no BCC) when unset.
    """
    return os.environ.get('CAMPSITE_FINDER_BCC') or None
