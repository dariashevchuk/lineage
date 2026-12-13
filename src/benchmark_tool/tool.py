import os
from contextlib import ExitStack
from pathlib import Path

import database
import helpers
import knowledge_graph
from config import csv_nn_directory, csv_test_directory, csv_train_directory
from helpers import use_constraints, use_data, use_fks, use_schema

scenario_types = {
    1 : 'select',
    2 : 'transformation',
    3 : 'join',
    4 : 'deduplication',
    5 : 'derived',
    6 : 'materialized',
    7 : 'recursive',
    8 : 'tabular',
    9 : 'partitioning',
    10 : 'temporary',
    11 : 'notrans_sel_tsf',
    12 : 'linear_sel_tsf',
    13 : 'nonlinear_sel_tsf',
    14 : 'notrans_join_tsf',
    15 : 'linear_join_tsf',
    16 : 'nonlinear_join_tsf',
    17 : 'notrans_uni_tsf',
    18 : 'linear_uni_tsf',
    19 : 'nonlinear_uni_tsf',

}

def print_menu():
    print('1. Clean database.')
    print('2. Add scenario.')
    print('3. Create CSVs and save them in train directory.')
    print('4. Create CSVs and save them in test directory.')
    print('5. Create training knowledge graph.')
    print('6. Create test knowledge graph.')
    print('7. Create training file.')
    print('8. Create test file.')
    print('9. Create training part of benchmark. (All scenario types)')
    print('10. Create test part of benchmark. (All scenario types)')
    print('11. Put all training scenarios into database (scenario 1 = test - for publication, not very practical option)')
    print('12. Put all test scenarios into database (scenario 1 = test - for publication, not very practical option)')
    print('13. Exit.')
def scenario_type_menu():
    print('1. Select based scenarios')
    print('2. Transformation based scenarios')
    print('3. Join based scenarios')
    print('4. Data deduplication')
    print('5. Derived views')
    print('6. Materialized summary tables')
    print('7. Recursive queries and hierarchical data')
    print('8. Tabular operation based objects')
    print('9. Partitioned data processing')
    print('10. Temporary table utilization')
    print('11. Select based scenarios with no transformations')
    print('12. Select based scenarios with linear transformations')
    print('13. Select based scenarios with non-linear transformations')
    print('14. Join based scenarios with no transformations')
    print('15. Join based scenarios with linear transformations')
    print('16. Join based scenarios with non-linear transformations')
    print('17. Union based scenarios with no transformations')
    print('18. Union based scenarios with linear transformations')
    print('19. Union based scenarios with non-linear transformations')

def create_csv_data(target_directory):

    helpers.clean_directory(target_directory)
    connection = database.create_connection()
    table_data = []
    skipped_lineage_entries = 0
    for table_info in database.get_all_tables_info(connection):
        table_name = table_info[2]
        db_name = '['+table_name+']' if ' ' in table_name else table_name

        onto_name = helpers.parse_name(db_name)
        file_name = onto_name + ".data.csv"
        table_data.append((db_name, onto_name, file_name))
    for table in table_data:
        (db_name, onto_name, file_name) = table
        db_name_f = db_name.strip('[').rstrip(']')
       
        schema = database.get_table_schema(connection, db_name_f)
        schema_filename = onto_name+".schema.csv"
        with open(os.path.join(target_directory,schema_filename), 'w+', encoding='utf8') as schema_file:
                    schema_file.writelines(";".join([str(attr).replace(';',',') for attr in entry]) + os.linesep[0] for entry in schema)
        constraints = database.get_table_constraints(connection, db_name_f)
        constraints_filename = onto_name+".constraints.csv"
        with open(os.path.join(target_directory,constraints_filename), 'w+', encoding='utf8') as constraints_file:
                    constraints_file.writelines(";".join([str(attr).replace(';',',') for attr in entry]) + os.linesep[0] for entry in constraints)
            
        fks = database.get_table_fks(connection, db_name_f)
        fks_filename = onto_name+".fks.csv"
        with open(os.path.join(target_directory,fks_filename), 'w+', encoding='utf8') as fks_file:
                    fks_file.writelines(";".join([str(attr).replace(';',',') for attr in entry]) + os.linesep[0] for entry in fks)
            
        with open(os.path.join(target_directory,file_name), 'w+', encoding='utf8') as table_file:
            for entry in database.get_all_data(connection, db_name):
                parsed_entry = [str(cell).replace(';',',') for cell in entry]
                table_file.write(";".join(parsed_entry) + os.linesep[0])
    view_data = [] 
    print('Skipped lineage entries (has to be greater than 0 in the training set for the system to be evaluated properly): ', skipped_lineage_entries)
    for view_info in database.get_all_views_info(connection):
        view_name = view_info[2]
        # if not view_name.startswith('vw'): continue
        db_name = '['+view_name+']' if ' ' in view_name else view_name
        onto_name = helpers.parse_name(db_name)
        file_name = onto_name + ".vw.csv"
        view_data.append((db_name, onto_name, file_name))
    for view in view_data:
        (db_name, onto_name, file_name) = view
        with open(os.path.join(target_directory,file_name), 'w+', encoding='utf8') as view_file:
            for entry in database.get_all_data(connection, db_name):
                parsed_entry = [str(cell).replace(';','.') for cell in entry]
                view_file.write(";".join(parsed_entry) + os.linesep[0])
    connection.close()
def create_training_files(ontology, inductive = False, suffix = ''):
    experiment = Path('src/graph_tool/experiment').read_text().strip()
    train_name = 'train_gold.txt' if inductive else 'train.txt'
    with ExitStack() as stack:
        train_file = stack.enter_context(open(f'csv/kgs/{experiment}/{train_name}','w+', encoding='utf8'))
        if inductive:
            test_file = stack.enter_context(open(f'csv/kgs/{experiment}/test.txt','w+', encoding='utf8'))
        for individual in ontology.individuals():
            for prop in individual.get_properties():
                for value in prop[individual]:
                    if(hasattr(value,'name')):
                        value_str = value.name
                    else:
                        value_str = str(value)
                    value_str = value_str.replace(' ','_')
                    value_str = value_str.replace('put-dataset-data-lineage-individuals-base.','')
                    value_str = value_str.replace('training_files\\train_kg.','')
                    value_str = value_str.replace('training_files\\test_kg.','')
                    individual_name = 'ind_' + individual.name if inductive else 'orig_' + individual.name
                    value_name = 'ind_' + value_str if inductive else 'orig_' + value_str
                    # rng = random.random()
                    # if rng < 0.9 : continue
                    if inductive:
                        if 'derived' not in prop.python_name.lower():
                            train_file.write(f"{value_name}\t{prop.python_name+'_inverse'}\t{individual_name}\n")
                            train_file.write(f"{individual_name}\t{prop.python_name}\t{value_name}\n")
                        else:
                            test_file.write(f"{value_name}\t{prop.python_name+'_inverse'}\t{individual_name}\n")
                            test_file.write(f"{individual_name}\t{prop.python_name}\t{value_name}\n")
                    else:
                        train_file.write(f"{value_name}\t{prop.python_name+'_inverse'}\t{individual_name}\n")
                        train_file.write(f"{individual_name}\t{prop.python_name}\t{value_name}\n")
    


def main():
    running = True
    while(running):
        print_menu()
        option = input("Choose an option: ")
        if option == '1':
            connection = database.create_connection()
            database.grant_permissions_to_database_directory()
            database.clean_database(connection)
            database.clear_lineage_structures(connection)
            connection.close()
        elif option == '2':
            scenario_type_menu()
            scenario_type = int(input("Choose scenario type: "))
            scenario_number = int(input("Choose scenario(1-20 or 0 for all; -1 for all but 1-3; -2 for 1-3): "))
            connection = database.create_connection()
            if scenario_number == 0:
                for i in range(20):
                    database.create_scenario(connection, scenario_types[scenario_type], i)
            elif scenario_number == -1:
                for i in range(3,20,1):
                    database.create_scenario(connection, scenario_types[scenario_type], i)
            elif scenario_number == -2:
                for i in range(0,3,1):
                    database.create_scenario(connection, scenario_types[scenario_type], i)
            else:
                database.create_scenario(connection, scenario_types[scenario_type], scenario_number)
            connection.close()
        elif option == '3':
            create_csv_data(csv_train_directory)
        elif option == '4':
            create_csv_data(csv_test_directory)
        elif option == '5':
            ontology = knowledge_graph.load_base_ontology()
            knowledge_graph.create_graph(ontology,csv_train_directory, use_constraints = use_constraints, use_schema = use_schema, use_fks = use_fks, use_data = use_data)
            knowledge_graph.create_lineage_structures_in_graph(ontology,csv_train_directory)
            ontology.save(os.path.join(csv_nn_directory, 'train_kg.rdf'))
        elif option == '6':
            ontology = knowledge_graph.load_base_ontology()
            knowledge_graph.create_graph(ontology,csv_test_directory, use_constraints = use_constraints, use_schema = use_schema, use_fks = use_fks, use_data = use_data)
            knowledge_graph.create_lineage_structures_in_graph(ontology,csv_test_directory)
            ontology.save(os.path.join(csv_nn_directory, 'test_kg.rdf'))
        elif option == '7':
            ontology = knowledge_graph.load_ontology(os.path.join(csv_nn_directory, 'train_kg.rdf'))
            create_training_files(ontology,False)
        elif option == '8':
            ontology = knowledge_graph.load_ontology(os.path.join(csv_nn_directory, 'test_kg.rdf'))
            create_training_files(ontology,True)
        elif option == '9':
            connection = database.create_connection()
            exclude = int(input('Which scenario should be excluded? (And later added to the test set) [1-5]'))
            chosen_scenarios = []
            for i in range(5):
                if i+1 != exclude:
                    chosen_scenarios.append(i+1)
            print('Adding scenarios...')
            for scenario_type in range(10):
                for scenario_number in chosen_scenarios:
                    try:
                        database.create_scenario(connection, scenario_types[scenario_type+1], scenario_number, verbose=True)
                    except Exception:  # noqa: BLE001
                        print(scenario_types[scenario_type+1], scenario_number, 'failed')
            print('Generating CSVs...')
            create_csv_data(csv_train_directory)
            print('Creating graph...')
            ontology = knowledge_graph.load_base_ontology()
            knowledge_graph.create_graph(ontology,csv_train_directory)
            knowledge_graph.create_lineage_structures_in_graph(ontology,csv_train_directory)
            ontology.save(os.path.join(csv_nn_directory, 'train_kg.rdf'))
            print('Creating training files...')
            create_training_files(ontology,False)
            connection.close()
        elif option == '10':
            connection = database.create_connection()
            include = int(input('Which scenario should be included in testing? (It should not be in the training part) [1-5]'))
            chosen_scenarios = [include]
            scenario_type_menu()
            scenario_type_picked = int(input('Which scenario type should be included (0=all)'))
            scenarios_types = [0,1,2,3,4,5,6,7,8,9]
            if scenario_type_picked != 0:
                scenarios_types = [scenario_type_picked-1]
            print('Adding scenarios...')
            for scenario_type in scenarios_types:
                for scenario_number in chosen_scenarios:
                    try:
                        database.create_scenario(connection, scenario_types[scenario_type+1], scenario_number, verbose=True)
                    except Exception:  # noqa: BLE001
                        print(scenario_types[scenario_type+1], scenario_number, 'failed')
            print('Generating CSVs...')
            create_csv_data(csv_test_directory)
            print('Creating graph...')
            ontology = knowledge_graph.load_base_ontology()
            knowledge_graph.create_graph(ontology,csv_test_directory)
            knowledge_graph.create_lineage_structures_in_graph(ontology,csv_test_directory)
            ontology.save(os.path.join(csv_nn_directory, 'test_kg.rdf'))
            print('Creating training files...')
            if scenario_type_picked == 0:
                suffix = ''
            else:
                suffix = '_' + scenario_types[scenario_type_picked]
            create_training_files(ontology,True, suffix=suffix)
            connection.close()
        elif option == '11':
            connection = database.create_connection()
            for j in range(10):
                for i in [2,3,4,5]:
                        database.create_scenario(connection, scenario_types[j+1], i)
            connection.close()
        elif option == '12':
            connection = database.create_connection()
            for j in range(10):
                for i in [1]:
                        database.create_scenario(connection, scenario_types[j+1], i)
            connection.close()
        elif option == '13':
            running = False
        else:
            print('invalid option')
        if(running): input('Continue...')
if __name__ == "__main__":

    main()