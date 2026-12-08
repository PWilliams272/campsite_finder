"""One set of site categories, shared by the catalog, the checker, emails and the UI."""

# Order matters: the first matching rule wins ("GROUP TENT ONLY" is a group site).
_RULES = (
    ('management', ('MANAGEMENT',)),
    ('day_use', ('PICNIC', 'DAY USE', 'PARKING')),
    ('group', ('GROUP',)),
    ('equestrian', ('EQUESTRIAN', 'HORSE')),
    ('cabin', ('CABIN', 'YURT', 'LOOKOUT', 'SHELTER')),
    ('boat', ('BOAT', 'MOORING', 'ANCHORAGE')),
    ('walk_to', ('WALK', 'HIKE')),
    ('tent', ('TENT',)),
    ('rv', ('RV', 'TRAILER')),
    ('standard', ('STANDARD',)),
)

# Categories a camper can ask for, in display order.
LABELS = {
    'standard': 'Standard',
    'tent': 'Tent only',
    'rv': 'RV',
    'walk_to': 'Walk / hike in',
    'group': 'Group',
    'cabin': 'Cabin / shelter',
    'equestrian': 'Equestrian',
    'boat': 'Boat in',
    'other': 'Other',
}


def categorize(campsite_type, type_of_use=None):
    """
    Maps recreation.gov's free-form campsite type to a category.

    Args:
        campsite_type (str): e.g. "TENT ONLY NONELECTRIC".
        type_of_use (str, optional): "Overnight" or "Day".

    Returns:
        str: A key of LABELS, or 'management' / 'day_use' (never alertable).
    """
    if str(type_of_use or '').strip().lower() == 'day':
        return 'day_use'
    words = f" {str(campsite_type or '').upper()} "
    for category, needles in _RULES:
        if any(f' {needle} ' in words for needle in needles):
            return category
    return 'other'
