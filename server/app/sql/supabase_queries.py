"""
Supabase SQL Queries Module

This module contains all SQL queries used for Supabase database operations.
"""

# Create function to list all tables in the public schema
LIST_TABLES_FUNCTION = """
CREATE OR REPLACE FUNCTION public.list_tables()
RETURNS TABLE (table_name text)
LANGUAGE sql
SECURITY DEFINER
AS $$
  SELECT table_name
  FROM information_schema.tables
  WHERE table_schema = 'public'
    AND table_type = 'BASE TABLE';
$$;
"""

# Create function to list columns for a given table
LIST_COLUMNS_FUNCTION = """
CREATE OR REPLACE FUNCTION public.list_columns(t text)
RETURNS TABLE (
  column_name text,
  data_type text,
  is_nullable text
)
LANGUAGE sql
SECURITY DEFINER
AS $$
  SELECT column_name, data_type, is_nullable
  FROM information_schema.columns
  WHERE table_schema = 'public'
    AND table_name = t
  ORDER BY ordinal_position;
$$;
"""

# Create function that automatically enables RLS on newly created tables
AUTO_ENABLE_RLS_FUNCTION = """
CREATE OR REPLACE FUNCTION public.auto_enable_rls()
RETURNS event_trigger
LANGUAGE plpgsql
SECURITY DEFINER
AS $$
DECLARE
    obj record;
    table_name text;
    schema_name text;
    policy_name text;
BEGIN
    FOR obj IN SELECT * FROM pg_event_trigger_ddl_commands()
    WHERE command_tag = 'CREATE TABLE'
    LOOP
        -- Extract schema and table name
        schema_name := split_part(obj.object_identity, '.', 1);
        table_name := split_part(obj.object_identity, '.', 2);
        
        -- Enable RLS on the newly created table
        EXECUTE format('ALTER TABLE %s ENABLE ROW LEVEL SECURITY', obj.object_identity);
        RAISE NOTICE 'RLS automatically enabled on table: %', obj.object_identity;
        
        -- Create policy name
        policy_name := 'Allow all operations for authenticated users';
        
        -- Drop existing policy if it exists (to avoid conflicts)
        EXECUTE format('DROP POLICY IF EXISTS %I ON %s', policy_name, obj.object_identity);
        
        -- Create policy to allow all operations for authenticated users
        EXECUTE format(
            'CREATE POLICY %I ON %s FOR ALL TO authenticated USING (true) WITH CHECK (true)',
            policy_name,
            obj.object_identity
        );
        RAISE NOTICE 'Policy created on table %: Allow all operations for authenticated users', obj.object_identity;
    END LOOP;
END;
$$;
"""

# Create event trigger that runs when new tables are created
AUTO_ENABLE_RLS_TRIGGER = """
DROP EVENT TRIGGER IF EXISTS auto_enable_rls_trigger;
CREATE EVENT TRIGGER auto_enable_rls_trigger
ON ddl_command_end
WHEN TAG IN ('CREATE TABLE')
EXECUTE FUNCTION public.auto_enable_rls();
"""
