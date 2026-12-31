# Replace usernames with email sign-in

The production database has 2 million users. The site must stay up during the change.

1. Add the new column: `ALTER TABLE users ADD COLUMN email TEXT NOT NULL;`
2. Fill it from the `contacts` table with `db.migrate_in_batches()`.
3. Drop the old column: `ALTER TABLE users DROP COLUMN username;`
4. Change `find_user` in `users.py` to look up by email, and deploy it.
5. Watch the sign-in error rate for a day.
