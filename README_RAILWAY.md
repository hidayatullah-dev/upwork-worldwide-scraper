# Upwork Job Scraper - Railway Deployment

🌍 **Worldwide Job Scraping with Hardcoded Login**

This scraper automatically logs into Upwork and scrapes jobs from all countries worldwide, not just USA.

## 🚀 Quick Deploy to Railway

### Step 1: Push to GitHub
```bash
git add .
git commit -m "Railway deployment ready"
git push origin main
```

### Step 2: Deploy on Railway
1. Go to [railway.app](https://railway.app)
2. Click "New Project"
3. Select "Deploy from GitHub repo"
4. Choose your repository
5. Railway will automatically deploy!

## 🔧 Configuration

### Environment Variables (Optional)
You can customize the scraper by setting these environment variables in Railway:

- `SEARCH_QUERY` - What to search for (default: "developer")
- `JOB_LIMIT` - How many jobs to scrape (default: 50)

### Hardcoded Settings
- **Login**: `javidsajid719@gmail.com` / `Heaven@200`
- **Worldwide Search**: Always enabled
- **Output**: JSON and CSV files

## 🌍 Worldwide Features

This scraper is specifically configured to get jobs from ALL countries:

- ✅ **Contractor Location**: ANY
- ✅ **Location Filter**: Global
- ✅ **Geo Filter**: Worldwide
- ✅ **Client Location**: Any country
- ✅ **No Location Restrictions**: Enabled

## 📊 Output Files

After scraping, you'll get:
- `results.json` - Full job data in JSON format
- `results.csv` - Job data in CSV format for Excel
- `data/jobs/csv/` - Additional CSV files with detailed data

## 🔍 What You'll See in Logs

```
🌍 Starting Upwork Scraper with Worldwide Configuration...
🚀 Running on Railway: production
🔍 Search Query: developer
📊 Job Limit: 50
🔐 FORCED LOGIN enabled for user: javidsajid719@gmail.com
🌍 FORCING WORLDWIDE SEARCH - Overriding any location restrictions
🌍 Worldwide parameters active: contractor_location=ANY, location_filter=global...
✅ Scraping completed! Found 50 jobs
💾 Results saved to results.json
💾 Results also saved as results.csv
```

## 🛠️ Troubleshooting

### If you get USA-only jobs:
1. Check logs for "🌍 Worldwide parameters active"
2. Verify the search URL in logs
3. Try different search queries

### If scraping fails:
1. Check Railway logs for errors
2. Verify login credentials are correct
3. Check if Upwork is blocking requests

### If you get banned:
1. Add delays between requests
2. Use different search queries
3. Try different deployment regions

## 📈 Expected Results

With worldwide configuration, you should see:
- Jobs from all countries (US, UK, Canada, Australia, etc.)
- International clients
- Global freelancer opportunities
- Diverse project types

## 🔄 Customization

To change search parameters, modify the environment variables in Railway:

1. Go to your Railway project
2. Click on "Variables"
3. Add or modify:
   - `SEARCH_QUERY=python developer`
   - `JOB_LIMIT=100`

## 🎯 Why Railway?

- ✅ **Free tier available**
- ✅ **Multiple server locations**
- ✅ **Good IP reputation**
- ✅ **Easy GitHub integration**
- ✅ **Low ban rate**
- ✅ **Better worldwide results than Apify**

## 📞 Support

If you need help:
1. Check the Railway logs
2. Verify your configuration
3. Test the search URL manually
4. Try different search queries

## 🎉 Success!

Once deployed, your scraper will:
1. Automatically login to Upwork
2. Search for jobs worldwide
3. Extract detailed job information
4. Save results in multiple formats
5. Run on Railway's global infrastructure

**Enjoy your worldwide job data! 🌍**
