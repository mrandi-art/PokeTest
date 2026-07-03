# PokeNova Bot Configuration

# List of authorized admin IDs
ADMIN_IDS = [5242138546, 123456789, 987654321]

def is_admin(user_id):
    return user_id in ADMIN_IDS
