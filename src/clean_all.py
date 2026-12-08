"""Run every cleaning step in the right order.

Run:  python src/clean_all.py
"""
import clean_legacy
import clean_se16
import clean_tracker

if __name__ == "__main__":
    clean_legacy.main()      # 1. jobs, containers, charges (the others need jobs.csv)
    print()
    clean_se16.main()        # 2. customs, permits, parties; adds party_id to jobs.csv
    print()
    clean_tracker.main()     # 3. Excel tracker, cross-checked against jobs and containers