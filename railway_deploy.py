#!/usr/bin/env python3
"""
Railway deployment script for Upwork scraper with worldwide data
"""

import os
import asyncio
import json
import sys
from main import main

# Railway environment variables
RAILWAY_ENVIRONMENT = os.getenv('RAILWAY_ENVIRONMENT', 'production')
PORT = int(os.getenv('PORT', 8000))

# Get search parameters from environment variables
SEARCH_QUERY = os.getenv('SEARCH_QUERY', 'developer')
JOB_LIMIT = int(os.getenv('JOB_LIMIT', '50'))

# Worldwide search configuration
WORLDWIDE_CONFIG = {
    "credentials": {
        "username": "javidsajid719@gmail.com",
        "password": "Heaven@200"
    },
    "search": {
        "query": SEARCH_QUERY,
        "limit": JOB_LIMIT,
        "worldwide": True,
        "contractor_location": "ANY",
        "location_filter": "global",
        "geo_filter": "worldwide",
        "any_location": "true",
        "no_location_restriction": "true",
        "worldwide": "true",
        "global": "true",
        "location": "any",
        "country": "any",
        "clientLocation": "any",
        "freelancerLocation": "any",
        "location_check": "false",
        "localMarket": "false"
    },
    "general": {
        "save_csv": True,
        "extract_reviews": True
    }
}

async def run_scraper():
    """Run the scraper with worldwide configuration"""
    print("🌍 Starting Upwork Scraper with Worldwide Configuration...")
    print(f"🚀 Running on Railway: {RAILWAY_ENVIRONMENT}")
    print(f"🔍 Search Query: {SEARCH_QUERY}")
    print(f"📊 Job Limit: {JOB_LIMIT}")
    
    try:
        # Run the main scraper function
        results = await main(WORLDWIDE_CONFIG)
        
        print(f"✅ Scraping completed! Found {len(results)} jobs")
        
        # Save results to file
        with open('results.json', 'w') as f:
            json.dump(results, f, indent=2)
        
        print("💾 Results saved to results.json")
        
        # Also save as CSV for easy access
        if results:
            import pandas as pd
            df = pd.DataFrame(results)
            df.to_csv('results.csv', index=False)
            print("💾 Results also saved as results.csv")
        
        return results
        
    except Exception as e:
        print(f"❌ Error during scraping: {e}")
        import traceback
        traceback.print_exc()
        return []

if __name__ == "__main__":
    # Run the scraper
    results = asyncio.run(run_scraper())
    print(f"🏁 Scraping finished with {len(results)} results")
    
    # Exit with appropriate code
    if results:
        print("🎉 Success! Check results.json and results.csv for your data")
        sys.exit(0)
    else:
        print("❌ No results found. Check the logs for errors.")
        sys.exit(1)
