"""Countries a product can ship from (ISO 3166 codes). China first: most products ship from China."""

COUNTRIES = [
    ("CN", "China"), ("BD", "Bangladesh"), ("HK", "Hong Kong"), ("TW", "Taiwan"), ("IN", "India"),
    ("PK", "Pakistan"), ("VN", "Vietnam"), ("TH", "Thailand"), ("MY", "Malaysia"), ("ID", "Indonesia"),
    ("SG", "Singapore"), ("KR", "South Korea"), ("JP", "Japan"), ("TR", "Turkey"), ("AE", "United Arab Emirates"),
    ("SA", "Saudi Arabia"), ("LK", "Sri Lanka"), ("NP", "Nepal"), ("GB", "United Kingdom"), ("DE", "Germany"),
    ("IT", "Italy"), ("FR", "France"), ("ES", "Spain"), ("NL", "Netherlands"), ("US", "United States"),
    ("CA", "Canada"), ("AU", "Australia"),
]
NAMES = dict(COUNTRIES)
