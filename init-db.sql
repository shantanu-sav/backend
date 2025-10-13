-- Database initialization script
-- This script creates the vibeuser and grants necessary permissions

-- Create the database (if it doesn't exist)
-- Note: This will be created automatically by POSTGRES_DB env var

-- Create the vibeuser (if it doesn't exist)
DO
$do$
BEGIN
   IF NOT EXISTS (
      SELECT FROM pg_catalog.pg_roles
      WHERE  rolname = 'vibeuser') THEN
      
      CREATE ROLE vibeuser WITH LOGIN PASSWORD 'password';
   END IF;
END
$do$;

-- Grant necessary permissions to vibeuser
GRANT ALL PRIVILEGES ON DATABASE vibedb TO vibeuser;

-- Make vibeuser the owner of the database
ALTER DATABASE vibedb OWNER TO vibeuser;

-- Grant schema permissions (for future objects)
GRANT ALL ON SCHEMA public TO vibeuser;

-- Set default privileges for future tables
ALTER DEFAULT PRIVILEGES IN SCHEMA public GRANT ALL ON TABLES TO vibeuser;
ALTER DEFAULT PRIVILEGES IN SCHEMA public GRANT ALL ON SEQUENCES TO vibeuser;
ALTER DEFAULT PRIVILEGES IN SCHEMA public GRANT ALL ON FUNCTIONS TO vibeuser;