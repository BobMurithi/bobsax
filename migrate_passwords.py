#!/usr/bin/env python3
"""
Password Migration Script
Migrates existing plaintext passwords to bcrypt hashes.
Run this ONCE after deploying the security update.
"""

import os
import psycopg2
from psycopg2.extras import RealDictCursor
import bcrypt

def get_db_connection():
    return psycopg2.connect(
        host=os.getenv('PGHOST'),
        database=os.getenv('PGDATABASE'),
        user=os.getenv('PGUSER'),
        password=os.getenv('PGPASSWORD'),
        port=os.getenv('PGPORT', 5432)
    )

def hash_password(password):
    salt = bcrypt.gensalt(rounds=12)
    return bcrypt.hashpw(password.encode('utf-8'), salt).decode('utf-8')

def is_bcrypt_hash(value):
    """Check if a value is already a bcrypt hash"""
    if not value:
        return False
    return value.startswith('$2a$') or value.startswith('$2b$') or value.startswith('$2y$')

def migrate_passwords():
    print("Starting password migration...")
    
    conn = get_db_connection()
    cur = conn.cursor(cursor_factory=RealDictCursor)
    
    cur.execute('SELECT id, email, password FROM users')
    users = cur.fetchall()
    
    migrated = 0
    skipped = 0
    
    for user in users:
        if is_bcrypt_hash(user['password']):
            print(f"  Skipping user {user['email']} - password already hashed")
            skipped += 1
            continue
        
        hashed = hash_password(user['password'])
        
        cur.execute(
            'UPDATE users SET password = %s, updated_at = CURRENT_TIMESTAMP WHERE id = %s',
            (hashed, user['id'])
        )
        print(f"  Migrated password for user {user['email']}")
        migrated += 1
    
    conn.commit()
    cur.close()
    conn.close()
    
    print(f"\nMigration complete!")
    print(f"  Migrated: {migrated} users")
    print(f"  Skipped (already hashed): {skipped} users")

if __name__ == '__main__':
    migrate_passwords()
