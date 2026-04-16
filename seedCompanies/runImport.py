import sys; sys.path.append('/home/liamh/cpan-314/cpan-314')
from managers import CSVManager
from seedCompanies.importCompanies import create_companies


csv_manager = CSVManager()
companies = create_companies()
 
# Import
csv_manager.write_companies(companies) 