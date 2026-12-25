import sys; sys.path.insert(0,".")
import logging; logging.basicConfig(level=logging.WARNING)
from app.data import rates as R
print("AUC",R.ktb_auctions(28))
