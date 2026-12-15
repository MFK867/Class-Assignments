"""Network security group evaluator for the five-zone design (default deny)."""
RULES = [  # (source zone, destination zone, port, action) - exactly the example rules in the blueprint
    ("internet", "web", 443, "allow"),
    ("web", "app", 8080, "allow"),
    ("app", "db", 5432, "allow"),
    ("admin_vpn", "bastion", 22, "allow"),
]


def evaluate(src, dst, port, rules=RULES):
    for r_src, r_dst, r_port, action in rules:
        if (src, dst, port) == (r_src, r_dst, r_port):
            return action
    return "deny"  # default-deny: anything not explicitly allowed is blocked


FLOWS = [  # (src, dst, port, expected)
    ("internet", "web", 443, "allow"),
    ("web", "app", 8080, "allow"),
    ("app", "db", 5432, "allow"),
    ("admin_vpn", "bastion", 22, "allow"),
    ("internet", "web", 80, "deny"),
    ("internet", "app", 8080, "deny"),
    ("internet", "db", 5432, "deny"),
    ("internet", "bastion", 22, "deny"),
    ("web", "db", 5432, "deny"),
    ("web", "bastion", 22, "deny"),
    ("admin_vpn", "db", 5432, "deny"),
    ("app", "backup", 443, "deny"),
    ("internet", "backup", 443, "deny"),
]
