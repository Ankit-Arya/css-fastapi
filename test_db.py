import db_file

print("Module:", db_file.__file__)
print("Users:", db_file.users_collection)
print("Notices:", db_file.notices_collection)