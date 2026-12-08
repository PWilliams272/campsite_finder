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


_VEHICLES = {'RV', 'TRAILER', 'FIFTH WHEEL', 'PICKUP CAMPER', 'CARAVAN/CAMPER VAN', 'POP UP'}


def _shelter_site(equipment, access):
    """
    recreation.gov uses "SHELTER" both for ordinary campsites with a shade roof
    and for huts you sleep in. A drive-up one that takes tents or vehicles is
    the former. Returns None for the latter.
    """
    if any(word in str(access or '').lower() for word in ('hike', 'walk', 'boat')):
        return None
    names = {str(e).upper() for e in equipment or []}
    if names & _VEHICLES:
        return 'standard'
    return 'tent' if any('TENT' in n for n in names) else None


def categorize_site(site):
    """categorize() for one RIDB campsite record."""
    access = next((a.get('AttributeValue') for a in site.get('ATTRIBUTES') or []
                   if a.get('AttributeName') == 'Site Access'), None)
    return categorize(site.get('CampsiteType'), site.get('TypeOfUse'),
                      [e.get('EquipmentName') for e in site.get('PERMITTEDEQUIPMENT') or []], access)


def categorize(campsite_type, type_of_use=None, equipment=None, access=None):
    """
    Maps recreation.gov's free-form campsite type to a category.

    Args:
        campsite_type (str): e.g. "TENT ONLY NONELECTRIC".
        type_of_use (str, optional): "Overnight" or "Day".
        equipment (list, optional): Names of permitted equipment.
        access (str, optional): The "Site Access" attribute, e.g. "Hike-In".

    Returns:
        str: A key of LABELS, or 'management' / 'day_use' (never alertable).
    """
    if str(type_of_use or '').strip().lower() == 'day':
        return 'day_use'
    words = f" {str(campsite_type or '').upper()} "
    for category, needles in _RULES:
        if any(f' {needle} ' in words for needle in needles):
            if category == 'cabin' and ' SHELTER ' in words and ' CABIN ' not in words:
                return _shelter_site(equipment, access) or category
            return category
    return 'other'
