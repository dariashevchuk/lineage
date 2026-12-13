import os
import subprocess

import requests
from config import (
    db_database,
    db_directory,
    db_hostname,
    db_password,
    db_service,
    db_user,
)
from mssql_python import connect
from mssql_python.connection import Connection
from queries import (
    create_database,
    create_lineage_structure,
    drop_database,
    get_all_tables,
    get_all_views,
    get_table_constraints_generator,
    get_table_fks_generator,
    get_table_schema_generator,
    scenarios,
)


def grant_permissions_to_database_directory():
    if os.name != "nt":
        # icacls is Windows-only; a Linux/Docker server keeps its files in its own data folder.
        return
    folder_path = db_directory
    service_account = f"NT SERVICE\\{db_service}"
    command = f'icacls "{folder_path}" /grant "{service_account}:(OI)(CI)F" /T /C'
    try:
        subprocess.run(command, shell=True, check=True)
        print(f"Permissions granted to {service_account} on {folder_path}")
    except subprocess.CalledProcessError as e:
        print("Error setting permissions:", e)

def drain_results(cursor):
    # A batch with many statements (e.g. cursor loops) returns one result per statement.
    # Consume them all so the whole batch runs and an error in a later statement is raised
    # (without this, e.g. a failing INSERT after the first statement goes unnoticed).
    while cursor.nextset():
        pass

def execute_query(connection, query):
    cursor = connection.cursor()
    cursor.execute(query)
    drain_results(cursor)
    cursor.close()
def execute_sql_script(connection, script, verbose = False):
    statements = [s.strip() for s in script.splitlines()]
    batch = ""
    cursor = connection.cursor()
    cursor.execute(f"USE {db_database}")
    for line in statements:
        if line.upper() == "GO":
            if batch.strip():
                try:
                    cursor.execute(batch)
                    drain_results(cursor)
                    connection.commit()
                except Exception as e:
                    print("batch:",batch)
                    print("Error executing batch:", e)
                    raise
                batch = ""
        else:
            batch += line + "\n"

    if batch.strip():
        try:
            cursor.execute(batch)
            drain_results(cursor)
            connection.commit()
        except Exception as e:
            print("batch:",batch)
            print("Error executing batch:", e)
            raise

    cursor.close()
    if not verbose:
        print("Script executed successfully!")
def execute_sql_script_from_file(connection, script_file):
    with open(script_file,'r') as file:
        script = file.read()
        execute_sql_script(connection, script)
def execute_sql_script_from_url(connection, script_url):
    print("Downloading the script...")
    script = requests.get(script_url).text 
    execute_sql_script(connection, script)
def clear_lineage_structures(connection):
    execute_sql_script(connection, create_lineage_structure)
def clean_database(connection):
    print("Switching to master")
    execute_query(connection,"USE master")
    print("Deleting Northind database")
    execute_query(connection,drop_database)
    print("Creating new database")
    execute_query(connection,create_database)
    print("Switching to a new databse")
    execute_query(connection,f"USE {db_database}")
    print("Creating a fresh Northwind schema and filling it with data")
    execute_sql_script_from_file(connection,'src/benchmark_tool/db_script.sql')
    print("Creating the lineage structure")


def create_connection():
    if db_user:
        auth = f"UID={db_user};PWD={db_password};"
    else:
        auth = "Trusted_Connection=yes;"
    connection_string = (
    f"SERVER={db_hostname};"
    f"DATABASE=master;"
    + auth +
    "Encrypt=yes;"
    "TrustServerCertificate=yes;"
    )
    conn = connect(connection_string)
    conn.autocommit = True
    return conn


def create_scenario(connection, type, number, verbose = False):
    scenario = scenarios[type][number-1]['script']
    if not verbose:
        print(f'Addding a {type} scenario number {number}')
    execute_sql_script(connection, scenario, verbose = verbose)
    
def get_all_tables_info(connection : Connection):
    cursor = connection.cursor()
    cursor.execute(f"USE {db_database}")
    tables = cursor.execute(get_all_tables)
    yield from tables

def get_all_views_info(connection : Connection):
    cursor = connection.cursor()
    cursor.execute(f"USE {db_database}")
    tables = cursor.execute(get_all_views)
    yield from tables
def get_table_schema(connection : Connection, object_name):
    cursor = connection.cursor()
    cursor.execute(f"USE {db_database}")
    query = get_table_schema_generator(object_name )

    data = cursor.execute(query)
    yield from data
def get_table_constraints(connection : Connection, object_name):
    cursor = connection.cursor()
    cursor.execute(f"USE {db_database}")
    query = get_table_constraints_generator(object_name )

    data = cursor.execute(query)
    yield from data
def get_table_fks(connection : Connection, object_name):
    cursor = connection.cursor()
    cursor.execute(f"USE {db_database}")
    query = get_table_fks_generator(object_name )

    data = cursor.execute(query)
    yield from data
def get_all_data(connection : Connection, object_name ):
    cursor = connection.cursor()
    cursor.execute(f"USE {db_database}")
    data = cursor.execute(f"SELECT * FROM {object_name}")
    description = cursor.description
    column_names = tuple(col[0] for col in description)
    column_types = tuple(col[1] for col in description)
    yield column_names
    yield column_types
    yield from data



def create_all_scenarios():
    grant_permissions_to_database_directory()
    conn = create_connection()
    clean_database(conn)
    clear_lineage_structures(conn)
    create_scenario(conn,'select',1)
    create_scenario(conn,'select',2)
    create_scenario(conn,'select',3)
    create_scenario(conn,'select',4)
    create_scenario(conn,'select',5)
    create_scenario(conn,'join',1)
    create_scenario(conn,'join',2)
    create_scenario(conn,'join',3)
    create_scenario(conn,'join',4)
    create_scenario(conn,'join',5)
    create_scenario(conn,'transformation',1)
    create_scenario(conn,'transformation',2)
    create_scenario(conn,'transformation',3)
    create_scenario(conn,'transformation',4)
    create_scenario(conn,'transformation',5)
    conn.close()


def main():
    conn = create_connection()
    for entry in get_all_data(conn, "vw_EmployeeBasicInfo"):
        print(entry)

    conn.close()

if __name__ == "__main__":
    main()