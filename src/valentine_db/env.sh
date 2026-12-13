# Connection settings for the local SQL Server in Docker.
# Use:  source src/valentine_db/env.sh
export LINEAGE_DB_HOST=127.0.0.1,1433
export LINEAGE_DB_USER=sa
export LINEAGE_DB_PASSWORD='Lineage_dev_2026!'
# macOS only: the SQL Server driver needs Homebrew's OpenSSL 3.
if [ "$(uname)" = "Darwin" ] && [ -d /opt/homebrew/opt/openssl@3/lib ]; then
  export DYLD_LIBRARY_PATH=/opt/homebrew/opt/openssl@3/lib
fi
