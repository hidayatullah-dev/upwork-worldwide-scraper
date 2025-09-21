import argparse
import asyncio
import csv
import datetime
import json
import logging
import os
import re
import time
import ast
import sys
import pandas as pd
import requests
import concurrent.futures
import io
import contextlib
import js2py
from bs4 import BeautifulSoup
from camoufox import AsyncCamoufox
from playwright.async_api import Page, BrowserContext, TimeoutError as PlaywrightTimeoutError
from playwright._impl._errors import TargetClosedError
from utils.logger import Logger

from camoufox_captcha import solve_captcha

UPWORK_MAIN_CATEGORIES = {
    # Main Categories
    "accounting & consulting": "531770282584862721",
    "admin support": "531770282580668416",
    "customer service": "531770282580668417",
    "data science & analytics": "531770282580668420",
    "design & creative": "531770282580668421",
    "engineering & architecture": "531770282584862722",
    "it & networking": "531770282580668419",
    "legal": "531770282584862723",
    "sales & marketing": "531770282580668422",
    "translation": "531770282584862720",
    "web, mobile & software dev": "531770282580668418",
    "writing": "531770282580668423",
}
# Subcategories
UPWORK_SUBCATEGORIES = {
    # accounting & consulting
    "personal & professional coaching": "1534904461833879552",
    "accounting & bookkeeping": "531770282601639943",
    "financial planning": "531770282601639945",
    "recruiting & human resources": "531770282601639946",
    "management consulting & analysis": "531770282601639944",
    "other - accounting & consulting": "531770282601639947",
    # admin support
    "data entry & transcription services": "531770282584862724",
    "virtual assistance": "531770282584862725",
    "project management": "531770282584862728",
    "market research & product reviews": "531770282584862726",
    # customer service
    "community management & tagging": "1484275072572772352",
    "customer service & tech support": "531770282584862730",
    # data science & analytics
    "data analysis & testing": "531770282593251330",
    "data extraction & etl": "531770282593251331",
    "data mining & management": "531770282589057038",
    "ai & machine learning": "531770282593251329",
    # design & creative
    "art & illustration": "531770282593251335",
    "audio & music production": "531770282593251341",
    "branding & logo design": "1044578476142100480",
    "nft, ar/vr & game art": "1356688560628174848",
    "graphic, editorial & presentation design": "531770282593251334",
    "performing arts": "1356688565288046592",
    "photography": "531770282593251340",
    "product design": "531770282601639953",
    "video & animation": "1356688570056970240",
    # engineering & architecture
    "building & landscape architecture": "531770282601639949",
    "chemical engineering": "531770282605834240",
    "civil & structural engineering": "531770282601639950",
    "contract manufacturing": "531770282605834241",
    "electrical & electronic engineering": "531770282601639951",
    "interior & trade show design": "531770282605834242",
    "energy & mechanical engineering": "531770282601639952",
    "physical sciences": "1301900647896092672",
    "3d modeling & cad": "531770282601639948",
    # it & networking
    "database management & administration": "531770282589057033",
    "erp & crm software": "531770282589057034",
    "information security & compliance": "531770282589057036",
    "network & system administration": "531770282589057035",
    "devops & solution architecture": "531770282589057037",
    # legal
    "corporate & contract law": "531770282605834246",
    "international & immigration law": "1484275156546932736",
    "finance & tax law": "531770283696353280",
    "public law": "1484275408410693632",
    # sales & marketing
    "digital marketing": "531770282597445636",
    "lead generation & telemarketing": "531770282597445634",
    "marketing, pr & brand strategy": "531770282593251343",
    # translation
    "language tutoring & interpretation": "1534904461842268160",
    "translation & localization services": "531770282601639939",
    # web, mobile & software dev
    "blockchain, nft & cryptocurrency": "1517518458442309632",
    "ai apps and integration": "1737190722360750082",
    "desktop application development": "531770282589057025",
    "ecommerce development": "531770282589057026",
    "game design & development": "531770282589057027",
    "mobile development": "531770282589057024",
    "other - software development": "531770282589057032",
    "product management": "531770282589057030",
    "qa & testing": "531770282589057031",
    "scripts & utilities": "531770282589057028",
    "web & mobile design": "531770282589057029",
    "web development": "531770282584862733",
    # writing
    "sales & marketing copywriting": "1534904462131675136",
    "content writing": "1301900640421842944",
    "editing & proofreading services": "531770282597445644",
    "professional & business writing": "531770282597445646"
}

def normalize_search_params(params: dict, credentials_provided: bool, buffer: int = 5) -> tuple[dict, int]:
    """
    Normalize search parameters from config or input JSON for Upwork job search URL.

    :param params: Dictionary of search parameters (from config or user input)
    :type params: dict
    :param credentials_provided: Whether Upwork credentials are provided (affects access to some filters)
    :type credentials_provided: bool
    :return: Tuple of (normalized_params dict, limit int)
    """
    result = {}

    # Get and validate the limit (no buffer here)
    try:
        limit = int(params.get('limit', 5)) + buffer
    except (ValueError, TypeError):
        limit = 5
        logger.warning("Invalid limit value in config, using default limit of 5")
    
    # Set per_page parameter to the next allowed Upwork value >= limit
    allowed_per_page = [10, 20, 50]
    per_page = min([v for v in allowed_per_page if v >= limit] or [50])
    result['per_page'] = str(per_page)
    
    # Fixed price categories and custom range
    if 'fixed_price_catagory_num' in params:
        amount_ranges = {
            "1": "0-99",
            "2": "100-499",
            "3": "500-999",
            "4": "1000-4999",
            "5": "5000-"
        }
        ranges = []
        for cat in params['fixed_price_catagory_num']:
            if cat in amount_ranges:
                ranges.append(amount_ranges[cat])
        if params.get('fixed_min') and params.get('fixed_max'):
            ranges.append(f"{params['fixed_min']}-{params['fixed_max']}")
        if ranges:
            result['amount'] = ','.join(ranges)
    
    # Client hires (convert min/max to ranges)
    if 'hires_min' in params or 'hires_max' in params:
        ranges = []
        min_val = int(params.get('hires_min', 0))
        max_val = int(params.get('hires_max', float('inf')))
        if min_val <= 9 and max_val >= 1:
            ranges.append('1-9')
        if max_val >= 10:
            ranges.append('10-')
        if ranges:
            result['client_hires'] = ','.join(ranges)
    
    # Expertise level (contractor tier)
    if 'expertise_level_number' in params:
        result['contractor_tier'] = ','.join(params['expertise_level_number'])
    
    # Duration
    if 'projectDuration' in params:
        result['duration_v3'] = ','.join(params['projectDuration'])
    
    # Hourly rate range
    if 'hourly_min' in params and 'hourly_max' in params:
        result['hourly_rate'] = f"{params['hourly_min']}-{params['hourly_max']}"
    
    # Job type (hourly/fixed)
    job_types = []
    if params.get('hourly'):
        job_types.append('0')
    if params.get('fixed'):
        job_types.append('1')
    if job_types:
        result['t'] = ','.join(job_types)
    
    # Workload mapping
    if 'workload' in params:
        workload_map = {
            'part_time': 'as_needed',
            'full_time': 'full_time'
        }
        result['workload'] = ','.join(workload_map[w] for w in params['workload'] if w in workload_map)
    
    # Sort order
    if 'sort' in params:
        sort_map = {
            'relevance': 'relevance+desc',
            'newest': 'recency',
            'client_total_charge': 'client_total_charge+desc',
            'client_rating': 'client_rating+desc'
        }
        result['sort'] = sort_map.get(params['sort'], params['sort'])
    
    # Query building
    q_parts = []
    
    # Main query
    if params.get('query'):
        q_parts.append(params['query'])
    
    # Any words (OR)
    if params.get('search_any'):
        words = params['search_any'].split()
        q_parts.append(f"({' OR '.join(words)})")
    
    if q_parts:
        result['q'] = ' AND '.join(q_parts)
    
    # Pass through boolean/string params that map directly
    for key in ['contract_to_hire', 'previous_clients']:
        if key in params:
            result[key] = str(params[key]).lower()

    # Previously login required fields - now available to all (removed credential requirement)
    # Proposal number (proposals filter) from a direct string input
    if 'proposal_num' in params and params['proposal_num']:
        result['proposals'] = ','.join(params['proposal_num'])
    # payment verified
    if 'payment_verified' in params and params['payment_verified']:
        result['payment_verified'] = '1'
    

    # Categories (main category UID and subcategory UID)
    if 'category' in params and params['category']:
        main_cat_uids = []
        sub_cat_uids = []
        for cat_name in params['category']:
            cat_name_lower = cat_name.lower()
            if cat_name_lower in UPWORK_MAIN_CATEGORIES:
                main_cat_uids.append(UPWORK_MAIN_CATEGORIES[cat_name_lower])
            elif cat_name_lower in UPWORK_SUBCATEGORIES:
                sub_cat_uids.append(UPWORK_SUBCATEGORIES[cat_name_lower])
            else:
                logger.warning(f"Category '{cat_name}' not found in any category map, skipping.")

        if main_cat_uids:
            result['category2_uid'] = ','.join(main_cat_uids)
        if sub_cat_uids:
            result['subcategory2_uid'] = ','.join(sub_cat_uids)
    
    # Force worldwide search by setting appropriate location parameters
    # Based on research: we need to actively prevent client location filtering
    # and ensure freelancer location isn't restricted
    
    # Prevent client location filtering (don't filter by client's country)
    # This ensures we get jobs from clients worldwide, not just US clients
    if 'client_location' not in params:
        # Don't set clientLocation parameter - this allows clients from all countries
        pass
    
    # ALWAYS force worldwide search - override any location restrictions
    # This ensures we get jobs from all locations regardless of input parameters
    logger.info("🌍 FORCING WORLDWIDE SEARCH - Overriding any location restrictions")
    
    # ALWAYS set worldwide parameters - override any existing location restrictions
    # This tells Upwork that freelancers from any location can apply
    # Use correct Upwork API parameters for worldwide search
    # Based on Upwork's actual search URL parameters
    result['contractor_location'] = 'ANY'  # Allow contractors from any location
    result['location_filter'] = 'global'  # Set location filter to global
    result['geo_filter'] = 'worldwide'     # Geographic filter for worldwide
    
    # Additional parameters that work with Upwork's current API
    result['any_location'] = 'true'        # Explicitly allow any location
    result['no_location_restriction'] = 'true'  # Remove location restrictions
    
    # Try Upwork's specific worldwide parameters
    result['worldwide'] = 'true'           # Enable worldwide search
    result['global'] = 'true'              # Global search flag
    result['location'] = 'any'             # Any location
    result['country'] = 'any'              # Any country
    
    # Additional Upwork-specific parameters for worldwide search
    result['clientLocation'] = 'any'       # Allow clients from any location
    result['freelancerLocation'] = 'any'   # Allow freelancers from any location
    result['location_check'] = 'false'     # Disable location checking
    result['localMarket'] = 'false'        # Disable local market restriction
    
    # Override any existing location parameters that might restrict search
    result.pop('freelancer_location', None)  # Remove any existing freelancer location restriction
    result.pop('client_location', None)     # Remove any existing client location restriction
    
    return result, limit

def build_upwork_search_url(params: dict) -> str:
    """
    Build an Upwork job search URL from the given parameters dict.

    :param params: Dictionary of normalized search parameters
    :type params: dict
    :return: Upwork job search URL as a string
    :rtype: str
    """
    base_url = params.get('base_url', 'https://www.upwork.com/nx/search/jobs/')
    # Advanced search logic for 'q'
    q_parts = []
    if params.get('all_words'):
        q_parts.append(params['all_words'])
    if params.get('any_words'):
        q_parts.append('(' + ' OR '.join(params['any_words'].split()) + ')')
    if params.get('none_words'):
        q_parts.append(' '.join(f'-{w}' for w in params['none_words'].split()))
    if params.get('exact_phrase'):
        q_parts.append(f'"{params["exact_phrase"]}"')
    if params.get('title_search'):
        q_parts.append(' '.join(f'title:{w}' for w in params['title_search'].split()))
    q = ' '.join(q_parts) if q_parts else params.get('q', '')
    # If only 'q' is present, return minimal URL
    minimal_keys = {'q', 'base_url'}
    if set(params.keys()).issubset(minimal_keys):
        from urllib.parse import urlencode
        return f"{base_url}?" + urlencode({'q': q})
    # Otherwise, add filters if present
    url_params = {'q': q}
    filter_keys = [
        'amount', 'client_hires', 'hourly_rate', 'payment_verified', 'per_page',
        'sort', 't', 'contract_to_hire', 'contractor_tier', 'duration_v3',
        'nbs', 'previous_clients', 'proposals', 'workload', 'category2_uid', 'subcategory2_uid',
        # NEW: Worldwide search parameters to actively enable global results
        'contractor_location', 'location_filter', 'geo_filter', 'any_location', 'no_location_restriction',
        'worldwide', 'global', 'location', 'country', 'clientLocation', 'freelancerLocation', 'location_check', 'localMarket'
    ]
    for k in filter_keys:
        if k in params:
            url_params[k] = params[k]
    # Add any extra params present in config/inputJson (but avoid duplicates)
    # Exclude old location-restricting parameters but allow our new worldwide parameters
    old_location_params = ['freelancer_location', 'worldwide_search', 'region']
    excluded_keys = ['base_url', 'all_words', 'any_words', 'none_words', 'exact_phrase', 'title_search', 'q'] + filter_keys + old_location_params
    for k in params:
        if k not in url_params and k not in excluded_keys:
            url_params[k] = params[k]
    from urllib.parse import urlencode
    return f"{base_url}?" + urlencode(url_params)

async def safe_goto(
    page: Page,
    url: str,
    browser_context: BrowserContext,
    max_retries: int = 3,
    timeout: int = 30000,
    wait_untils: list[str] = ["domcontentloaded", "networkidle"]
) -> Page:
    """
    Safely navigate a Playwright page to a URL with retries and error handling.

    :param page: Playwright Page object to navigate
    :type page: Page
    :param url: URL to navigate to
    :type url: str
    :param browser_context: Playwright BrowserContext for creating new pages if needed
    :type browser_context: BrowserContext
    :param max_retries: Maximum number of navigation attempts
    :type max_retries: int
    :param timeout: Timeout for each navigation attempt (ms)
    :type timeout: int
    :param wait_untils: List of waitUntil events for navigation
    :type wait_untils: list[str]
    :return: The navigated Playwright Page object
    :rtype: Page
    """
    last_exc = None

    for attempt in range(1, max_retries + 1):
        for wait_until in wait_untils:
            try:
                logger.debug(f"[Attempt {attempt}] goto({url}) waitUntil={wait_until}")
                response = await page.goto(url, timeout=timeout, wait_until=wait_until)
                logger.debug(f"[Attempt {attempt}] Navigation succeeded (waitUntil={wait_until})")
                # return working page
                return page  
            except TargetClosedError:
                logger.warning("Page or browser crashed. Creating new page...")
                try:
                    page = await browser_context.new_page()
                except Exception as create_exc:
                    logger.exception("Failed to create new page after crash.")
                    raise create_exc
            except Exception as e:
                last_exc = e
                logger.debug(f"[Attempt {attempt}] goto failed: {e}")

    logger.error(f"⚠️ Failed to navigate to {url} after {max_retries} attempts", exc_info=last_exc)
    raise last_exc

async def login_process(
    login_url: str,
    page: Page,
    context: BrowserContext,
    username: str,
    password: str,
    max_attempts: int = 2
) -> bool:
    """
    Automate the Upwork login process using Playwright, with robust retry logic.
    Tries reloading and creating a new page, but does NOT clear cookies unless all else fails.

    :param login_url: Upwork login URL
    :type login_url: str
    :param page: Playwright Page object
    :type page: Page
    :param context: Playwright BrowserContext
    :type context: BrowserContext
    :param username: Upwork username/email
    :type username: str
    :param password: Upwork password
    :type password: str
    :param max_attempts: Maximum number of login attempts
    :type max_attempts: int
    :return: True if login succeeded, False otherwise
    :rtype: bool
    """
    for attempt in range(1, max_attempts + 1):
        try:
            page = await safe_goto(page, login_url, context, timeout=60000)
            await page.wait_for_selector('#login_username', timeout=10000)
            await page.fill('#login_username', username)
            logger.debug(f"Username entered: {username}")
            await page.press('#login_username', 'Enter')
            await asyncio.sleep(2)
            await page.wait_for_selector('#login_password', timeout=10000)
            await page.fill('#login_password', password)
            logger.debug(f"Password entered.")
            await page.press('#login_password', 'Enter')
            await asyncio.sleep(3)
            body_text = await page.locator('body').inner_text()
            if 'Verification failed. Please try again.' in body_text[:100] or 'Please fix the errors below' in body_text[:100]:
                logger.debug(f"Verification on login failed. Attempt {attempt}/{max_attempts}")
                # Try reloading or creating a new page, but do NOT clear cookies yet
                if attempt == max_attempts // 2:
                    logger.debug("Creating a new page due to repeated login failures.")
                    page = await context.new_page()
                continue
            logger.debug(f"Login process complete.")
            return True
        except Exception as e:
            logger.debug(f"Login attempt {attempt} failed: {e}")
            await asyncio.sleep(3)
    logger.error("⚠️ All login attempts failed.")
    return False

async def login_and_solve(
    page: Page,
    context: BrowserContext,
    username: str,
    password: str,
    search_url: str,
    login_url: str,
    credentials_provided: bool
) -> None:
    """
    Navigate to Upwork, solve captcha if present, and log in if credentials are provided.
    If a new context or cookies are cleared, re-solve captcha before login.

    :param page: Playwright Page object to use for navigation and interaction
    :type page: Page
    :param context: Playwright BrowserContext object
    :type context: BrowserContext
    :param username: Upwork username/email
    :type username: str
    :param password: Upwork password
    :type password: str
    :param search_url: Upwork job search URL to visit initially
    :type search_url: str
    :param login_url: Upwork login URL
    :type login_url: str
    :param credentials_provided: Whether Upwork credentials are provided (affects login behavior)
    :type credentials_provided: bool
    :return: Tuple of (page, context) after login/captcha (or attempted login)
    :rtype: tuple[Page, BrowserContext]
    """
    # go to search url
    await safe_goto(page, search_url, context)
    # bypass captcha
    logger.debug(f"Checking for captcha challenge...")
    captcha_solved = await solve_captcha(queryable=page, browser_context=context, captcha_type='cloudflare', challenge_type='interstitial', solve_attempts = 5, solve_click_delay = 6, wait_checkbox_attempts = 5, wait_checkbox_delay = 5, checkbox_click_attempts = 3, attempt_delay = 5)
    if captcha_solved:
        logger.debug(f"Successfully solved captcha challenge!")
    else:
        logger.warning(f"⚠️ No captcha challenge detected or failed to solve captcha.")
    # if credentials are provided, login
    if credentials_provided:
        logger.debug(f"Logging in...")
        login_success = await login_process(login_url, page, context, username, password)
        # if login fails, try clearing cookies and re-solving captcha
        if not login_success:
            logger.error("⚠️ Login failed after all attempts.")
            logger.info("🔴 Attempting last resort: clear cookies, re-solve captcha, and retry login...")
            try:
                await context.clear_cookies()
                page = await context.new_page()
                await safe_goto(page, search_url, context)
                # Re-solve captcha
                captcha_solved = await solve_captcha(queryable=page, browser_context=context, captcha_type='cloudflare', challenge_type='interstitial', solve_attempts = 5, solve_click_delay = 6, wait_checkbox_attempts = 5, wait_checkbox_delay = 5, checkbox_click_attempts = 3, attempt_delay = 5)
                if captcha_solved:
                    logger.info("✅ Captcha solved after clearing cookies. Retrying login...")
                else:
                    logger.warning("⚠️ Captcha could not be solved after clearing cookies.")
                # Retry login
                login_success = await login_process(login_url, page, context, username, password)
                if not login_success:
                    logger.error("⚠️Login still failed after last resort attempt (clear cookies, re-solve captcha, retry login). Aborting.")
                    # print body text
                    body_text = await page.locator('body').inner_text()
                    logger.debug(f"Body text: {body_text}")
                else:
                    logger.info("✅ Login succeeded after last resort attempt.")
                    # return page and context so that new context is used for scraping
                    return page, context
            except Exception as e:
                logger.error(f"⚠️ Exception during last resort login attempt: {e}")
    return page, context

def extract_nuxt_json_using_js2py(html: str) -> dict | None:
    """
    Extract and evaluate the window.__NUXT__ script content from HTML using js2py with fallback.

    :param html: HTML content as a string
    :type html: str
    :return: Parsed __NUXT__ JSON as a dict, or None if not found/parsable
    :rtype: dict or None
    """
    match = re.search(r'<script>window\.__NUXT__=([\s\S]*?)</script>', html)
    if not match:
        return None
    
    js_code = match.group(1).strip().rstrip(';')
    
    # Method 1: Try js2py (original approach)
    try:
        js_code_for_js2py = "var nuxt = " + js_code
        # Capture only js2py stdout, suppressing PyJs_LONG_1_ output
        with contextlib.redirect_stdout(io.StringIO()):
            context = js2py.EvalJs()
            context.execute(js_code_for_js2py)
        return context.nuxt.to_dict()
    except Exception as e:
        logger.debug(f"js2py failed with error: {e}, trying alternative parsing...")
    
    # Method 2: Try direct JSON parsing (for simpler structures)
    try:
        # Remove function calls and complex JavaScript, keep only JSON-like structures
        cleaned_js = js_code
        # Handle common JavaScript that breaks JSON parsing
        cleaned_js = re.sub(r'undefined', 'null', cleaned_js)
        cleaned_js = re.sub(r'new Date\([^)]+\)', '""', cleaned_js)
        # Try to extract the main object structure
        import json
        return json.loads(cleaned_js)
    except Exception as e:
        logger.debug(f"Direct JSON parsing also failed: {e}")
    
    # Method 3: Extract key data patterns with regex (last resort)
    try:
        data = {}
        # Try to extract basic job information even if full parsing fails
        title_match = re.search(r'"title":"([^"]+)"', js_code)
        if title_match:
            data['fallback_title'] = title_match.group(1)
        desc_match = re.search(r'"description":"([^"]+)"', js_code)
        if desc_match:
            data['fallback_description'] = desc_match.group(1)
        
        if data:
            logger.debug("Using regex fallback extraction for Nuxt data")
            return {'fallback_data': data}
    except Exception as e:
        logger.debug(f"Regex fallback also failed: {e}")
    
    logger.debug("All Nuxt extraction methods failed")
    return None

def extract_job_attributes_from_html(html: str, job_id: str, credentials_provided: bool = True) -> dict:
    """
    Extract job attributes from Upwork job HTML (using JSON and HTML fallback).

    :param html: HTML content of the job page
    :type html: str
    :param job_id: Job ID string
    :type job_id: str
    :param credentials_provided: Whether credentials are provided (affects restricted fields)
    :type credentials_provided: bool
    :return: Dictionary of extracted job attributes, keyed by job_id
    :rtype: dict
    """
    data = {}

    # 1. Extract JSON from full HTML
    nuxt_data = extract_nuxt_json_using_js2py(html)
    # FIXED: Don't exit early if Nuxt fails - continue to HTML fallback
    logger.debug(f"Nuxt data extraction {'successful' if nuxt_data else 'failed'} for job {job_id}")
    nuxt_job = None
    nuxt_buyer = None
    if nuxt_data:
        try:
            # Handle fallback data structure
            if 'fallback_data' in nuxt_data:
                fallback = nuxt_data['fallback_data']
                if 'fallback_title' in fallback:
                    data['title'] = fallback['fallback_title']
                if 'fallback_description' in fallback:
                    data['description'] = fallback['fallback_description']
                logger.debug(f"Using fallback Nuxt data for job {job_id}")
            else:
                # Normal Nuxt data structure
                nuxt_job = nuxt_data['state']['jobDetails']['job']
                nuxt_buyer = nuxt_data['state']['jobDetails']['buyer']
                # Extract categoryGroup/name
                if 'categoryGroup' in nuxt_job and 'name' in nuxt_job['categoryGroup']:
                    data['categoryGroup_name'] = nuxt_job['categoryGroup']['name']
                # Extract clientActivity/lastBuyerActivity
                if 'clientActivity' in nuxt_job and 'lastBuyerActivity' in nuxt_job['clientActivity']:
                    data['lastBuyerActivity'] = nuxt_job['clientActivity']['lastBuyerActivity']
                # Extract questions
                if 'questions' in nuxt_job:
                    data['questions'] = nuxt_job['questions']
                # Extract qualifications
                if 'qualifications' in nuxt_job:
                    data['qualifications'] = nuxt_job['qualifications']
        except Exception as e:
            logger.debug(f"Error parsing Nuxt data structure for job {job_id}: {e}")
            nuxt_job = None
            nuxt_buyer = None

    if nuxt_job:
        data['title'] = nuxt_job.get('title')
        data['description'] = nuxt_job.get('description')
        # Budget (fixed or hourly)
        if 'budget' in nuxt_job and 'amount' in nuxt_job['budget']:
            data['fixed_budget_amount'] = nuxt_job['budget']['amount']
        if 'extendedBudgetInfo' in nuxt_job:
            data['hourly_min'] = nuxt_job['extendedBudgetInfo'].get('hourlyBudgetMin')
            data['hourly_max'] = nuxt_job['extendedBudgetInfo'].get('hourlyBudgetMax')
        # Duration
        if 'engagementDuration' in nuxt_job:
            data['duration'] = nuxt_job['engagementDuration'].get('label')
        # Level
        if 'contractorTier' in nuxt_job:
            tier = nuxt_job['contractorTier']
            if tier == 1:
                data['level'] = 'ENTRY_LEVEL'
            elif tier == 2:
                data['level'] = 'INTERMEDIATE'
            elif tier == 3:
                data['level'] = 'EXPERT'
            else:
                data['level'] = tier
            
        # Type
        if 'type' in nuxt_job:
            data['type'] = 'Hourly' if nuxt_job['type'] == 2 else 'Fixed-price' if nuxt_job['type'] == 1 else None
        # Skills (ontologySkills, additionalSkills)
        skills = []
        if 'sands' in nuxt_data['state']['jobDetails']:
            sands = nuxt_data['state']['jobDetails']['sands']
            if 'ontologySkills' in sands:
                for group in sands['ontologySkills']:
                    if 'children' in group:
                        for child in group['children']:
                            if 'name' in child:
                                skills.append(child['name'])
            if 'additionalSkills' in sands:
                for skill in sands['additionalSkills']:
                    if 'name' in skill:
                        skills.append(skill['name'])
        if skills:
            data['skills'] = skills
        # Activity on this job
        if 'clientActivity' in nuxt_job:
            ca = nuxt_job['clientActivity']
            data['clientActivity_totalHired'] = ca.get('totalHired')
            data['clientActivity_totalInvitedToInterview'] = ca.get('totalInvitedToInterview')
            data['applicants'] = ca.get('totalApplicants')
            data['clientActivity_invitationsSent'] = ca.get('invitationsSent')
            data['clientActivity_unansweredInvites'] = ca.get('unansweredInvites')
        # Extract all fields regardless of credentials (removing login requirement)
        # Connects required
        if 'connects' in nuxt_data['state']['jobDetails']:
            connects = nuxt_data['state']['jobDetails']['connects']
            if connects:
                if 'requiredConnects' in connects:
                    data['connects_required'] = connects['requiredConnects']
        # Payment method verified
        if nuxt_buyer and 'isPaymentMethodVerified' in nuxt_buyer:
            data['payment_verified'] = nuxt_buyer['isPaymentMethodVerified']
        # Extract contractDate from buyer.company
        if nuxt_buyer and 'company' in nuxt_buyer and 'contractDate' in nuxt_buyer['company']:
            data['buyer_company_contractDate'] = nuxt_buyer['company']['contractDate']
        # Extract present fields from nuxt_job and nuxt_buyer
        # buyer/location/countryTimezone
        if nuxt_buyer and 'location' in nuxt_buyer and 'countryTimezone' in nuxt_buyer['location']:
            data['buyer_location_countryTimezone'] = nuxt_buyer['location']['countryTimezone']
        # buyer/location/offsetFromUtcMillis
        if nuxt_buyer and 'location' in nuxt_buyer and 'offsetFromUtcMillis' in nuxt_buyer['location']:
            data['buyer_location_offsetFromUtcMillis'] = nuxt_buyer['location']['offsetFromUtcMillis']
        # buyer/stats/totalJobsWithHires
        if nuxt_buyer and 'stats' in nuxt_buyer and 'totalJobsWithHires' in nuxt_buyer['stats']:
            data['buyer_stats_totalJobsWithHires'] = nuxt_buyer['stats']['totalJobsWithHires']
        # category/name
        if 'category' in nuxt_job and 'name' in nuxt_job['category']:
            data['category_name'] = nuxt_job['category']['name']
        # category/urlSlug
        if 'category' in nuxt_job and 'urlSlug' in nuxt_job['category']:
            data['category_urlSlug'] = nuxt_job['category']['urlSlug']
        # categoryGroup/urlSlug
        if 'categoryGroup' in nuxt_job and 'urlSlug' in nuxt_job['categoryGroup']:
            data['categoryGroup_urlSlug'] = nuxt_job['categoryGroup']['urlSlug']
        # contractorTier
        if 'contractorTier' in nuxt_job:
            data['contractorTier'] = nuxt_job['contractorTier']
        # currency
        if 'budget' in nuxt_job and 'currencyCode' in nuxt_job['budget']:
            data['currency'] = nuxt_job['budget']['currencyCode']
        # enterpriseJob
        if nuxt_buyer and 'isEnterprise' in nuxt_buyer:
            data['enterpriseJob'] = nuxt_buyer['isEnterprise']
        # isContractToHire
        if 'isContractToHire' in nuxt_job:
            data['isContractToHire'] = nuxt_job['isContractToHire']
        # numberOfPositionsToHire
        if 'numberOfPositionsToHire' in nuxt_job:
            data['numberOfPositionsToHire'] = nuxt_job['numberOfPositionsToHire']
        # premium
        if 'isPremium' in nuxt_job:
            data['premium'] = nuxt_job['isPremium']
        # Category group name
        if 'categoryGroup' in nuxt_job and 'name' in nuxt_job['categoryGroup']:
            data['categoryGroup_name'] = nuxt_job['categoryGroup']['name']
        # Last buyer activity
        if 'clientActivity' in nuxt_job and 'lastBuyerActivity' in nuxt_job['clientActivity']:
            data['lastBuyerActivity'] = nuxt_job['clientActivity']['lastBuyerActivity']
        # Qualifications
        if 'qualifications' in nuxt_job:
            data['qualifications'] = nuxt_job['qualifications']
        # Questions
        if 'questions' in nuxt_job:
            data['questions'] = nuxt_job['questions']
        # ts_create, ts_publish, ts_sourcing
        if 'createdOn' in nuxt_job:
            data['ts_create'] = nuxt_job['createdOn']
        if 'publishTime' in nuxt_job:
            data['ts_publish'] = nuxt_job['publishTime']

    # 2. Extract job-details-content div for HTML fallback
    soup = BeautifulSoup(html, 'html.parser')
    # Extract category from <title> tag (after the last dash)
    if not data.get('category'):
        title_tag = soup.find('title')
        if title_tag:
            title_text = title_tag.get_text(strip=True)
            if ' - ' in title_text:
                # Take the part after the last dash
                category = title_text.split(' - ')[-1].strip()
                data['category'] = category
    # Detect phone verification from HTML
    if not data.get('phone_verified'):
        phone_verified = False
        # Look for the specific structure: div.payment-verified + strong with 'Phone number verified'
        for parent in soup.find_all('div', class_='d-flex'):
            icon = parent.find('div', class_='payment-verified')
            strong = parent.find('strong')
            if icon and strong and 'Phone number verified' in strong.get_text(strip=True):
                phone_verified = True
                break
        data['phone_verified'] = phone_verified

    job_details_div = soup.find('div', class_='job-details-content')

    if job_details_div:
        # --- Enhanced extraction from <ul class="features ..."> for client/job info --- #
        features_ul = soup.find('ul', class_='features')
        if features_ul:
            for li in features_ul.find_all('li', recursive=False):
                data_qa = li.get('data-qa', '')
                # Client location
                if data_qa == 'client-location':
                    strong = li.find('strong')
                    if strong:
                        data['client_country'] = strong.get_text(strip=True)
                    div = li.find('div')
                    if div:
                        spans = div.find_all('span', class_='nowrap')
                        if len(spans) > 0:
                            data['buyer_location_city'] = spans[0].get_text(strip=True)
                        if len(spans) > 1:
                            data['buyer_location_localTime'] = spans[1].get_text(strip=True)
                # Job posting stats
                elif data_qa == 'client-job-posting-stats':
                    strong = li.find('strong')
                    if strong:
                        m = re.search(r'(\d+)\s+jobs posted', strong.get_text())
                        if m:
                            data['buyer_jobs_postedCount'] = int(m.group(1))
                    div = li.find('div')
                    if div:
                        m = re.search(r'(\d+)\s+open jobs?', div.get_text())
                        if m:
                            data['buyer_jobs_openCount'] = int(m.group(1))
                # Spend and hires
                elif li.find('strong', {'data-qa': 'client-spend'}):
                    spend_strong = li.find('strong', {'data-qa': 'client-spend'})
                    if spend_strong:
                        m = re.search(r'\$([\dKk,\.]+)', spend_strong.get_text())
                        if m:
                            val = m.group(1).replace(',', '')
                            if 'K' in val or 'k' in val:
                                data['client_total_spent'] = float(val.replace('K','').replace('k','')) * 1000
                            else:
                                data['client_total_spent'] = float(val)
                    hires_div = li.find('div', {'data-qa': 'client-hires'})
                    if hires_div:
                        hires_text = hires_div.get_text()
                        m = re.search(r'(\d+)\s+hires', hires_text)
                        if m:
                            data['client_hires'] = int(m.group(1))
                            data['clientActivity_totalHired'] = int(m.group(1))
                        m = re.search(r'(\d+)\s+active', hires_text)
                        if m:
                            data['buyer_stats_activeAssignmentsCount'] = int(m.group(1))
                # Hourly rate and hours
                elif li.find('strong', {'data-qa': 'client-hourly-rate'}):
                    rate_strong = li.find('strong', {'data-qa': 'client-hourly-rate'})
                    if rate_strong:
                        m = re.search(r'\$([\d\.]+)', rate_strong.get_text())
                        if m:
                            data['buyer_avgHourlyJobsRate_amount'] = float(m.group(1))
                    hours_div = li.find('div', {'data-qa': 'client-hours'})
                    if hours_div:
                        m = re.search(r'(\d+)', hours_div.get_text().replace(',', ''))
                        if m:
                            data['buyer_stats_hoursCount'] = int(m.group(1))
                # Company profile
                elif data_qa == 'client-company-profile':
                    industry_strong = li.find('strong', {'data-qa': 'client-company-profile-industry'})
                    if industry_strong:
                        data['client_industry'] = industry_strong.get_text(strip=True)
                    size_div = li.find('div', {'data-qa': 'client-company-profile-size'})
                    if size_div:
                        data['client_company_size'] = size_div.get_text(strip=True)

        # ------------------ HTML fallback for nuxt data ------------------ #
        logger.debug(f"Starting HTML fallback extraction for job {job_id}")
        
        # Enhanced extraction - ensure we get ALL fields regardless of credential status
        _extract_missing_csv_fields(job_details_div, data, soup)
        
        # Title
        if not data.get('title'):
            title_tag = job_details_div.find('h4')
            if title_tag:
                data['title'] = title_tag.get_text(strip=True)
                logger.debug(f"Extracted title from HTML for job {job_id}: {data['title'][:50]}...")
        
        # Description
        if not data.get('description'):
            # Try multiple selectors for description
            desc_selectors = [
                {'data-test': 'Description'},
                {'data-test': 'JobDescription'},
                {'class': 'break'},
                {'class': 'description'},
            ]
            
            for selector in desc_selectors:
                desc_div = job_details_div.find('div', selector)
                if desc_div:
                    # Try different text extraction methods
                    desc_text = None
                    desc_p = desc_div.find('p')
                    if desc_p:
                        desc_text = desc_p.get_text(separator='\n', strip=True)
                    else:
                        # Fallback to div text content
                        desc_text = desc_div.get_text(separator='\n', strip=True)
                    
                    if desc_text and len(desc_text) > 50:  # Only accept substantial descriptions
                        data['description'] = desc_text
                        logger.debug(f"Extracted description from HTML for job {job_id}: {len(data['description'])} chars")
                        break

        # Features (Type, Duration, Level, Hourly min/max, Fixed budget)
        features = job_details_div.find('ul', class_='features')
        hourly_vals = []
        if features:
            for item in features.find_all('li'):
                strong = item.find('strong')
                if not data.get('fixed_budget_amount') and not data.get('hourly_min') and not data.get('hourly_max'):
                    desc_div = item.find('div', class_='description')
                    # Fixed budget extraction
                    if desc_div and desc_div.get_text(strip=True) == 'Fixed-price':
                        budget_div = item.find('div', {'data-test': 'BudgetAmount'})
                        if budget_div:
                            strong_budget = budget_div.find('strong')
                            if strong_budget:
                                budget_text = strong_budget.get_text(strip=True)
                                budget_match = re.search(r'\$([\d,.]+)', budget_text)
                                if budget_match:
                                    data['fixed_budget_amount'] = float(budget_match.group(1).replace(',', ''))
                if not data.get('type'):
                    desc_div = item.find('div', class_='description')
                    if desc_div:
                        desc_text = desc_div.get_text(strip=True)
                        # Type
                        if desc_text in ['Hourly', 'Fixed-price']:
                            data['type'] = desc_text
                if not data.get('duration'):
                    desc_div = item.find('div', class_='description')
                    desc_text = desc_div.get_text(strip=True) if desc_div else None
                    if desc_text and 'Duration' in desc_text:
                        if strong and not data.get('duration'):
                            data['duration'] = strong.get_text(strip=True)
                if not data.get('level'):
                    desc_div = item.find('div', class_='description')
                    if desc_div:
                        desc_text = desc_div.get_text(strip=True)
                        if 'Experience Level' in desc_text:
                            if strong:
                                level_text = strong.get_text(strip=True).lower()
                                if 'entry' in level_text:
                                    data['level'] = 'ENTRY_LEVEL'
                                elif 'intermediate' in level_text:
                                    data['level'] = 'INTERMEDIATE'
                                elif 'expert' in level_text:
                                    data['level'] = 'EXPERT'
                                else:
                                    data['level'] = strong.get_text(strip=True)
                if not data.get('hourly_min') and not data.get('hourly_max'):
                    if strong:
                        text = strong.get_text(strip=True)
                        if text.startswith('$'):
                            try:
                                hourly_vals.append(float(text.replace('$','').replace(',','')))
                            except:
                                pass
        if len(hourly_vals) >= 2 and not (data.get('hourly_min') and data.get('hourly_max')):
            data['hourly_min'], data['hourly_max'] = hourly_vals[0], hourly_vals[1]
        elif len(hourly_vals) == 1 and not data.get('hourly_min'):
            data['hourly_min'] = hourly_vals[0]

        # After extracting all budget fields, set unused ones to 0
        if data.get('type') == 'Hourly':
            data['fixed_budget_amount'] = 0
        elif data.get('type') == 'Fixed-price':
            data['hourly_min'] = 0
            data['hourly_max'] = 0

        # Skills
        if not data.get('skills'):
            skills = []
            for badge in job_details_div.find_all('div', class_='air3-line-clamp'):
                skill = badge.get_text(strip=True)
                if skill:
                    skills.append(skill)
            if skills and not data.get('skills'):
                data['skills'] = skills

        # Client info
        if not data.get('client_country') or not data.get('buyer_location_city') or not data.get('buyer_location_localTime') or not data.get('client_company_size') or not data.get('client_industry') or not data.get('client_total_spent') or not data.get('client_hires') or not data.get('buyer_avgHourlyJobsRate_amount') or not data.get('buyer_stats_hoursCount') or not data.get('client_rating') or not data.get('client_reviews') or not data.get('buyer_jobs_postedCount') or not data.get('buyer_jobs_openCount'):
            # Updated selector for client section
            client_section = (
                job_details_div.find('div', {'data-test': 'about-client-container'})
                or job_details_div.find('div', {'data-test': 'AboutClientUser'}) or job_details_div.find('div', {'data-test': 'AboutClientVisitor'})
            )
            if not client_section:  # Removed credentials_provided requirement
                if logger.isEnabledFor(logging.DEBUG):
                    logger.debug(f"client_section is missing for job_id {job_id}. Saving job_details_div for debugging.")
                    os.makedirs('testing', exist_ok=True)
                    ts = datetime.datetime.now().strftime('%Y%m%d_%H%M%S')
                    with open(f'testing/client_section_missing_{ts}.html', 'w', encoding='utf-8') as f:
                        f.write(str(job_details_div))
            # Extract from ul.features inside client_section if present
            if client_section:
                features_ul = client_section.find('ul', class_='features')
                if features_ul:
                    for li in features_ul.find_all('li', recursive=False):
                        data_qa = li.get('data-qa', '')
                        # Client location
                        if data_qa == 'client-location':
                            strong = li.find('strong')
                            if strong:
                                data['client_country'] = strong.get_text(strip=True)
                            div = li.find('div')
                            if div:
                                spans = div.find_all('span', class_='nowrap')
                                if len(spans) > 0:
                                    data['buyer_location_city'] = spans[0].get_text(strip=True)
                                if len(spans) > 1:
                                    data['buyer_location_localTime'] = spans[1].get_text(strip=True)
                        # Job posting stats
                        elif data_qa == 'client-job-posting-stats':
                            strong = li.find('strong')
                            if strong:
                                m = re.search(r'(\d+)\s+jobs posted', strong.get_text())
                                if m:
                                    data['buyer_jobs_postedCount'] = int(m.group(1))
                            div = li.find('div')
                            if div:
                                m = re.search(r'(\d+)\s+open jobs?', div.get_text())
                                if m:
                                    data['buyer_jobs_openCount'] = int(m.group(1))
                        # Spend and hires
                        elif li.find('strong', {'data-qa': 'client-spend'}):
                            spend_strong = li.find('strong', {'data-qa': 'client-spend'})
                            if spend_strong:
                                m = re.search(r'\$([\dKk,\.]+)', spend_strong.get_text())
                                if m:
                                    val = m.group(1).replace(',', '')
                                    if 'K' in val or 'k' in val:
                                        data['client_total_spent'] = float(val.replace('K','').replace('k','')) * 1000
                                    else:
                                        data['client_total_spent'] = float(val)
                            hires_div = li.find('div', {'data-qa': 'client-hires'})
                            if hires_div:
                                hires_text = hires_div.get_text()
                                m = re.search(r'(\d+)\s+hires', hires_text)
                                if m:
                                    data['client_hires'] = int(m.group(1))
                                    data['clientActivity_totalHired'] = int(m.group(1))
                                m = re.search(r'(\d+)\s+active', hires_text)
                                if m:
                                    data['buyer_stats_activeAssignmentsCount'] = int(m.group(1))
                        # Hourly rate and hours
                        elif li.find('strong', {'data-qa': 'client-hourly-rate'}):
                            rate_strong = li.find('strong', {'data-qa': 'client-hourly-rate'})
                            if rate_strong:
                                m = re.search(r'\$([\d\.]+)', rate_strong.get_text())
                                if m:
                                    data['buyer_avgHourlyJobsRate_amount'] = float(m.group(1))
                            hours_div = li.find('div', {'data-qa': 'client-hours'})
                            if hours_div:
                                m = re.search(r'(\d+)', hours_div.get_text().replace(',', ''))
                                if m:
                                    data['buyer_stats_hoursCount'] = int(m.group(1))
                        # Company profile
                        elif data_qa == 'client-company-profile':
                            industry_strong = li.find('strong', {'data-qa': 'client-company-profile-industry'})
                            if industry_strong:
                                data['client_industry'] = industry_strong.get_text(strip=True)
                            size_div = li.find('div', {'data-qa': 'client-company-profile-size'})
                            if size_div:
                                data['client_company_size'] = size_div.get_text(strip=True)
                # Extract rating
                if not data.get('client_rating'):
                    rating_div = client_section.find('div', class_='air3-rating-value-text')
                    if rating_div:
                        data['client_rating'] = rating_div.get_text(strip=True)
                # Extract reviews
                if not data.get('client_reviews'):
                    reviews_span = client_section.find('span', class_='nowrap mt-1')
                    if reviews_span:
                        data['client_reviews'] = reviews_span.get_text(strip=True)

        # Activity on this job (clientActivity/totalHired, clientActivity/totalInvitedToInterview)
        if not data.get('clientActivity_totalHired') or not data.get('clientActivity_totalInvitedToInterview'):
            activity_section = job_details_div.find('section', {'data-test': 'ClientActivity'})
            if activity_section:
                for li in activity_section.find_all('li', class_='ca-item'):
                    title_span = li.find('span', class_='title')
                    value_div = li.find('div', class_='value')
                    if title_span and value_div:
                        title = title_span.get_text(strip=True)
                        value = value_div.get_text(strip=True)
                        if title.startswith('Hires'):
                            try:
                                data['clientActivity_totalHired'] = int(value)
                            except:
                                pass
                        elif title.startswith('Interviewing'):
                            try:
                                data['clientActivity_totalInvitedToInterview'] = int(value)
                            except:
                                pass

        # Invites sent
        invites = None
        if not data.get('clientActivity_invitationsSent'):
            for li in job_details_div.find_all('li'):
                if 'Invites sent:' in li.get_text():
                    invites = li.find('div', class_='value')
                    if invites:
                        data['clientActivity_invitationsSent'] = invites.get_text(strip=True)
                    else:
                        text = li.get_text(strip=True)
                        match = re.search(r'Invites sent:\s*(\d+)', text)
                        if match:
                            data['clientActivity_invitationsSent'] = match.group(1)
                    break

        # Unanswered invites
        client_unanswered = None
        if not data.get('clientActivity_unansweredInvites'):
            for li in job_details_div.find_all('li'):
                if 'Unanswered invites:' in li.get_text():
                    client_unanswered = li.find('div', class_='value')
                    if client_unanswered:
                        data['clientActivity_unansweredInvites'] = client_unanswered.get_text(strip=True)
                    else:
                        text = li.get_text(strip=True)
                        match = re.search(r'Unanswered invites:\s*(\d+)', text)
                        if match:
                            data['clientActivity_unansweredInvites'] = match.group(1)
                    break

        # Connects required
        if not data.get('connects_required'):
            connects_div = job_details_div.find('div', {'data-test': 'ConnectsDesktop'})
            if connects_div:
                connects_text = connects_div.get_text(strip=True)
                match = re.search(r'Required Connects to submit a proposal:\s*(\d+)', connects_text)
                if match:
                    data['connects_required'] = int(match.group(1))

        # Payment method verified
        if not data.get('payment_verified'):
            payment_verified = False
            if job_details_div.find(string=re.compile('Payment method verified')):
                payment_verified = True
            data['payment_verified'] = payment_verified

        # Enhanced extraction for missing fields needed by custom CSV
        _extract_missing_csv_fields(job_details_div, data, soup)

    # Final validation - ensure we have at least basic job info
    if not data.get('title') and not data.get('description'):
        logger.debug(f"No title or description found for job {job_id}, marking as failed")
        return {job_id: None}
    
    logger.debug(f"Successfully extracted data for job {job_id}: title={'✓' if data.get('title') else '✗'}, description={'✓' if data.get('description') else '✗'}")
    return {job_id: data}

# COMMENTED OUT: Review extraction function - temporarily disabled
def extract_reviews_as_job_columns_DISABLED(html: str, job_id: str) -> dict:
    """
    DISABLED: Extract reviews from Upwork job HTML page and format as columns for job data.
    
    :param html: HTML content of the job page
    :type html: str
    :param job_id: Job ID string
    :type job_id: str
    :return: Dictionary of review data as columns to add to job data
    :rtype: dict
    """
    # Function disabled - return empty review data
    return {
        'total_reviews_count': 0,
        'client_review_1_project_title': None,
        'client_review_1_rating': None,
        'client_review_1_stars': None,
        'client_review_1_text': None,
        'client_review_1_freelancer_name': None,
        'client_review_1_freelancer_rating': None,
        'client_review_1_date_range': None,
        'client_review_1_project_type': None,
        'client_review_1_budget': None,
        'client_review_2_project_title': None,
        'client_review_2_rating': None,
        'client_review_2_stars': None,
        'client_review_2_text': None,
        'client_review_2_freelancer_name': None,
        'client_review_2_freelancer_rating': None,
        'client_review_2_date_range': None,
        'client_review_2_project_type': None,
        'client_review_2_budget': None,
        'client_review_3_project_title': None,
        'client_review_3_rating': None,
        'client_review_3_stars': None,
        'client_review_3_text': None,
        'client_review_3_freelancer_name': None,
        'client_review_3_freelancer_rating': None,
        'client_review_3_date_range': None,
        'client_review_3_project_type': None,
        'client_review_3_budget': None,
    }

# COMMENTED OUT: Original review extraction logic
"""
    review_data = {
        'total_reviews_count': 0,
        'client_review_1_project_title': None,
        'client_review_1_rating': None,
        'client_review_1_stars': None,
        'client_review_1_text': None,
        'client_review_1_freelancer_name': None,
        'client_review_1_freelancer_rating': None,
        'client_review_1_date_range': None,
        'client_review_1_project_type': None,
        'client_review_1_budget': None,
        'client_review_2_project_title': None,
        'client_review_2_rating': None,
        'client_review_2_stars': None,
        'client_review_2_text': None,
        'client_review_2_freelancer_name': None,
        'client_review_2_freelancer_rating': None,
        'client_review_2_date_range': None,
        'client_review_2_project_type': None,
        'client_review_2_budget': None,
        'client_review_3_project_title': None,
        'client_review_3_rating': None,
        'client_review_3_stars': None,
        'client_review_3_text': None,
        'client_review_3_freelancer_name': None,
        'client_review_3_freelancer_rating': None,
        'client_review_3_date_range': None,
        'client_review_3_project_type': None,
        'client_review_3_budget': None,
    }
    
    soup = BeautifulSoup(html, 'html.parser')
    
    # Look for client history section - based on your screenshot
    # Look for various possible review containers
    review_containers = (
        soup.find_all('div', string=re.compile(r"Client's recent history", re.I)) or
        soup.find_all('section', {'data-test': 'ClientHistory'}) or
        soup.find_all('div', class_='client-history') or
        soup.find_all('div', class_='reviews-section') or
        soup.find_all('section', {'data-test': 'Reviews'}) or
        soup.find_all('div', class_='client-reviews')
    )
    
    reviews_found = []
    
    for container in review_containers:
        # Find the parent container that holds all reviews
        if isinstance(container, str):
            continue
            
        # Look for individual review entries
        # Based on the screenshot structure, look for project entries
        review_items = (
            container.find_all('div', class_='review-item') or
            container.find_all('li', class_='review-item') or
            container.find_all('div', class_='client-review') or
            container.find_all('div', class_='project-item') or
            # Look for any div that contains star ratings and project titles
            container.find_all('div', string=re.compile(r'\d+\.\d+', re.I)) or
            # Find divs that contain the green project titles like in your screenshot
            [div.find_parent() for div in container.find_all('a', class_='link') if div.find_parent()] or
            # Look for any container with star patterns
            [div for div in container.find_all('div') if div.find('span', string='★') or 
             div.find_all('span', class_='star') or div.get_text().count('★') >= 3]
        )
        
        for item in review_items[:3]:  # Only get first 3 reviews
            if not item:
                continue
                
            review = {}
            item_text = item.get_text()
            
            # Extract project title - look for green links or bold text
            title_elem = (
                item.find('a', class_='link') or
                item.find('h4') or item.find('h3') or item.find('h5') or
                item.find('strong') or
                item.find('div', style=re.compile(r'color.*green', re.I))
            )
            if title_elem:
                review['project_title'] = title_elem.get_text(strip=True)
            
            # Extract rating from text (like "5.0" or "4.9")
            rating_match = re.search(r'(\d+\.\d+)', item_text)
            if rating_match:
                try:
                    review['rating'] = float(rating_match.group(1))
                    # Convert rating to star count (assuming 5-star scale)
                    review['stars'] = int(round(review['rating']))
                except ValueError:
                    pass
            
            # Count actual star symbols
            star_count = item_text.count('★') or item_text.count('⭐')
            if star_count > 0:
                review['stars'] = star_count
            
            # Extract review text - look for longer text passages
            text_elements = item.find_all(['p', 'div', 'span'])
            for elem in text_elements:
                text = elem.get_text(strip=True)
                # Look for substantial review text (more than 20 characters, contains common review words)
                if (len(text) > 20 and 
                    any(word in text.lower() for word in ['good', 'great', 'excellent', 'professional', 'work', 'project', 'deliver', 'recommend', 'amazing', 'understand'])):
                    review['text'] = text
                    break
            
            # Extract freelancer name - look for "To freelancer:" pattern
            freelancer_match = re.search(r'To freelancer:\s*([^.]+)', item_text)
            if freelancer_match:
                review['freelancer_name'] = freelancer_match.group(1).strip()
            
            # Extract date range (like "Oct 2024 - Aug 2025")
            date_match = re.search(r'([A-Za-z]{3}\s+\d{4}\s*-\s*[A-Za-z]{3}\s+\d{4})', item_text)
            if date_match:
                review['date_range'] = date_match.group(1)
            
            # Extract project type and budget information
            # Look for "Fixed-price" or "Hourly" and associated amounts
            if 'Fixed-price' in item_text:
                review['project_type'] = 'Fixed-price'
                budget_match = re.search(r'\$([0-9,]+\.?\d*)', item_text)
                if budget_match:
                    review['budget'] = budget_match.group(0)
            elif 'hrs @' in item_text or '/hr' in item_text:
                review['project_type'] = 'Hourly'
                # Extract hourly rate and hours
                hourly_match = re.search(r'(\d+)\s*hrs?\s*@\s*\$([0-9.]+)/hr', item_text)
                if hourly_match:
                    hours = hourly_match.group(1)
                    rate = hourly_match.group(2)
                    review['budget'] = f"{hours} hrs @ ${rate}/hr"
                else:
                    budget_match = re.search(r'\$([0-9,]+\.?\d*)', item_text)
                    if budget_match:
                        review['budget'] = budget_match.group(0)
            
            # Extract freelancer rating if different from overall rating
            # Look for patterns like "4.0 All delivered, good work"
            freelancer_rating_match = re.search(r'(\d+\.\d+)\s+[A-Za-z]', item_text)
            if freelancer_rating_match:
                try:
                    freelancer_rating = float(freelancer_rating_match.group(1))
                    if freelancer_rating != review.get('rating'):
                        review['freelancer_rating'] = freelancer_rating
                except ValueError:
                    pass
            
            # Only add review if it has meaningful content
            if review.get('project_title') or review.get('rating') or review.get('text'):
                reviews_found.append(review)
    
    # Fill in the review data columns
    review_data['total_reviews_count'] = len(reviews_found)
    
    for i, review in enumerate(reviews_found[:3], 1):  # Only first 3 reviews
        prefix = f'client_review_{i}_'
        review_data[f'{prefix}project_title'] = review.get('project_title')
        review_data[f'{prefix}rating'] = review.get('rating')
        review_data[f'{prefix}stars'] = review.get('stars')
        review_data[f'{prefix}text'] = review.get('text')
        review_data[f'{prefix}freelancer_name'] = review.get('freelancer_name')
        review_data[f'{prefix}freelancer_rating'] = review.get('freelancer_rating')
        review_data[f'{prefix}date_range'] = review.get('date_range')
        review_data[f'{prefix}project_type'] = review.get('project_type')
        review_data[f'{prefix}budget'] = review.get('budget')
    
    return review_data
"""

# COMMENTED OUT: Deprecated review extraction function - temporarily disabled  
def extract_reviews_from_html_DISABLED(html: str, job_id: str) -> list[dict]:
    """
    DISABLED: DEPRECATED function - Use extract_reviews_as_job_columns instead for integrated review data.
    Extract reviews from Upwork job HTML page.
    
    :param html: HTML content of the job page
    :type html: str
    :param job_id: Job ID string
    :type job_id: str
    :return: List of review dictionaries
    :rtype: list[dict]
    """
    # Function disabled - return empty list
    return []

# COMMENTED OUT: Original deprecated review extraction logic
"""
    reviews = []
    soup = BeautifulSoup(html, 'html.parser')
    
    # Look for review sections - these might be in different locations
    review_sections = soup.find_all('div', class_='reviews-section') or \
                     soup.find_all('section', {'data-test': 'Reviews'}) or \
                     soup.find_all('div', class_='client-reviews')
    
    for section in review_sections:
        # Look for individual review items
        review_items = section.find_all('div', class_='review-item') or \
                      section.find_all('li', class_='review-item') or \
                      section.find_all('div', class_='client-review')
        
        for item in review_items:
            review = {}
            
            # Extract project title
            title_elem = item.find('h4') or item.find('h3') or item.find('strong')
            if title_elem:
                review['project_title'] = title_elem.get_text(strip=True)
            
            # Extract overall project rating (stars and numerical)
            rating_elem = item.find('div', class_='rating') or item.find('span', class_='stars')
            if rating_elem:
                # Look for numerical rating
                rating_text = rating_elem.get_text(strip=True)
                rating_match = re.search(r'(\d+\.?\d*)', rating_text)
                if rating_match:
                    review['overall_rating'] = float(rating_match.group(1))
                
                # Count stars
                stars = rating_elem.find_all('span', class_='star') or rating_elem.find_all('i', class_='star')
                if stars:
                    review['overall_stars'] = len([s for s in stars if 'filled' in s.get('class', []) or 'active' in s.get('class', [])])
            
            # Extract main review text
            review_text_elem = item.find('p', class_='review-text') or item.find('div', class_='review-content')
            if review_text_elem:
                review['review_text'] = review_text_elem.get_text(strip=True)
                
                # Check if there's a "more" link
                more_link = review_text_elem.find('a', string=re.compile(r'more', re.I))
                if more_link:
                    review['has_more_text'] = True
            
            # Extract freelancer information
            freelancer_elem = item.find('a', href=re.compile(r'/freelancers/')) or item.find('span', class_='freelancer-name')
            if freelancer_elem:
                review['freelancer_name'] = freelancer_elem.get_text(strip=True)
                if freelancer_elem.has_attr('href'):
                    review['freelancer_profile_url'] = freelancer_elem['href']
            
            # Extract freelancer-specific rating
            freelancer_rating_elem = item.find('div', class_='freelancer-rating') or item.find('span', class_='freelancer-stars')
            if freelancer_rating_elem:
                rating_text = freelancer_rating_elem.get_text(strip=True)
                rating_match = re.search(r'(\d+\.?\d*)', rating_text)
                if rating_match:
                    review['freelancer_rating'] = float(rating_match.group(1))
                
                # Count freelancer stars
                stars = freelancer_rating_elem.find_all('span', class_='star') or freelancer_rating_elem.find_all('i', class_='star')
                if stars:
                    review['freelancer_stars'] = len([s for s in stars if 'filled' in s.get('class', []) or 'active' in s.get('class', [])])
            
            # Extract freelancer comment
            comment_elem = item.find('p', class_='freelancer-comment') or item.find('div', class_='freelancer-feedback')
            if comment_elem:
                review['freelancer_comment'] = comment_elem.get_text(strip=True)
                
                # Check if there's a "more" link for freelancer comment
                more_link = comment_elem.find('a', string=re.compile(r'more', re.I))
                if more_link:
                    review['freelancer_comment_has_more'] = True
            
            # Add job_id to each review
            review['job_id'] = job_id
            
            if review.get('project_title'):  # Only add if we have at least a project title
                reviews.append(review)
    
    return reviews
"""

def normalize_csv_column_names(data: dict) -> dict:
    """
    Convert technical field names to simple, user-friendly CSV column names.
    
    :param data: Dictionary with technical field names
    :type data: dict
    :return: Dictionary with normalized field names
    :rtype: dict
    """
    # Define mapping from technical names to simple, user-friendly names
    column_mapping = {
        # Basic job information
        'job_id': 'ID',
        'title': 'Title',
        'description': 'Description',
        'url': 'URL',
        'type': 'Type',
        'duration': 'Duration',
        'level': 'Level',
        'currency': 'Currency',
        
        # Budget information
        'fixed_budget_amount': 'Budget',
        'hourly_min': 'Min Rate',
        'hourly_max': 'Max Rate',
        
        # Category information
        'category': 'Category',
        'category_name': 'Category',
        'categoryGroup_name': 'Main Category',
        
        # Skills and requirements
        'skills': 'Skills',
        'qualifications': 'Requirements',
        'questions': 'Questions',
        
        # Client information
        'client_country': 'Country',
        'client_company_size': 'Company Size',
        'client_industry': 'Industry',
        'client_total_spent': 'Total Spent',
        'client_hires': 'Total Hires',
        'client_rating': 'Rating',
        'client_reviews': 'Reviews',
        
        # Client location
        'buyer_location_city': 'City',
        'buyer_location_localTime': 'Local Time',
        'buyer_location_countryTimezone': 'Timezone',
        
        # Client stats
        'buyer_jobs_postedCount': 'Jobs Posted',
        'buyer_jobs_openCount': 'Open Jobs',
        'buyer_avgHourlyJobsRate_amount': 'Avg Rate',
        'buyer_stats_hoursCount': 'Total Hours',
        'buyer_stats_totalJobsWithHires': 'Jobs with Hires',
        'buyer_stats_activeAssignmentsCount': 'Active Jobs',
        
        # Job activity
        'applicants': 'Applicants',
        'clientActivity_totalHired': 'Hired',
        'clientActivity_totalInvitedToInterview': 'Interviewed',
        'clientActivity_invitationsSent': 'Invites Sent',
        'clientActivity_unansweredInvites': 'Unanswered',
        'connects_required': 'Connects',
        
        # Verification and status
        'payment_verified': 'Payment Verified',
        'phone_verified': 'Phone Verified',
        'enterpriseJob': 'Enterprise',
        'isContractToHire': 'Contract to Hire',
        'premium': 'Premium',
        
        # Timestamps
        'ts_create': 'Created',
        'ts_publish': 'Published',
        'lastBuyerActivity': 'Last Activity',
        'buyer_company_contractDate': 'Member Since',
        
        # Other fields
        'numberOfPositionsToHire': 'Positions',
        'contractorTier': 'Tier',
        'buyer_location_offsetFromUtcMillis': 'UTC Offset',
        
        # Additional client details
        'client_member_since': 'Member Since',
        'client_hours_worked': 'Hours Worked',
        'client_active_status': 'Active Status',
        'contract_to_hire_details': 'Contract to Hire Details',
        'hourly_commitment': 'Hourly Commitment',
        
        # Review data columns
        'total_reviews_count': 'Total Reviews',
        'client_review_1_project_title': 'Review 1 Project',
        'client_review_1_rating': 'Review 1 Rating',
        'client_review_1_stars': 'Review 1 Stars', 
        'client_review_1_text': 'Review 1 Text',
        'client_review_1_freelancer_name': 'Review 1 Freelancer',
        'client_review_1_freelancer_rating': 'Review 1 Freelancer Rating',
        'client_review_1_date_range': 'Review 1 Date Range',
        'client_review_1_project_type': 'Review 1 Type',
        'client_review_1_budget': 'Review 1 Budget',
        'client_review_2_project_title': 'Review 2 Project',
        'client_review_2_rating': 'Review 2 Rating',
        'client_review_2_stars': 'Review 2 Stars',
        'client_review_2_text': 'Review 2 Text',
        'client_review_2_freelancer_name': 'Review 2 Freelancer',
        'client_review_2_freelancer_rating': 'Review 2 Freelancer Rating',
        'client_review_2_date_range': 'Review 2 Date Range',
        'client_review_2_project_type': 'Review 2 Type',
        'client_review_2_budget': 'Review 2 Budget',
        'client_review_3_project_title': 'Review 3 Project',
        'client_review_3_rating': 'Review 3 Rating',
        'client_review_3_stars': 'Review 3 Stars',
        'client_review_3_text': 'Review 3 Text',
        'client_review_3_freelancer_name': 'Review 3 Freelancer',
        'client_review_3_freelancer_rating': 'Review 3 Freelancer Rating',
        'client_review_3_date_range': 'Review 3 Date Range',
        'client_review_3_project_type': 'Review 3 Type',
        'client_review_3_budget': 'Review 3 Budget'
    }
    
    normalized_data = {}
    for key, value in data.items():
        # Use mapping if available, otherwise keep original key
        normalized_key = column_mapping.get(key, key)
        normalized_data[normalized_key] = value
    
    return normalized_data

def format_job_data_for_custom_csv(data: dict) -> dict:
    """
    Format job data according to user's exact CSV requirements.
    Maps scraped data to exact column structure requested by user.
    
    :param data: Dictionary with scraped job data
    :type data: dict
    :return: Dictionary formatted for custom CSV output with exact column names
    :rtype: dict
    """
    def get_clean_value(key, default=""):
        """Helper to get clean value or return empty string if missing"""
        value = data.get(key)
        if value is None or value == "" or value == [] or value == {}:
            return default
        return value
    
    def clean_date_time(timestamp):
        """Convert UTC timestamp to clean readable format"""
        if not timestamp:
            return ""
        try:
            if isinstance(timestamp, str) and timestamp.endswith('Z'):
                # Parse ISO format timestamp
                from datetime import datetime
                dt = datetime.fromisoformat(timestamp.replace('Z', '+00:00'))
                return dt.strftime('%Y-%m-%d %H:%M')
            return str(timestamp)
        except:
            return str(timestamp) if timestamp else ""
    
    def clean_skills(skills_list):
        """Convert skills list to clean comma-separated string"""
        if not skills_list or not isinstance(skills_list, list):
            return ""
        return ", ".join(str(skill) for skill in skills_list if skill)
    
    def clean_hourly_rate(data_dict):
        """Format hourly rate range cleanly"""
        hourly_min = data_dict.get('hourly_min')
        hourly_max = data_dict.get('hourly_max')
        
        if hourly_min and hourly_max:
            return f"${hourly_min}-${hourly_max}"
        elif hourly_min:
            return f"${hourly_min}+"
        elif hourly_max:
            return f"Up to ${hourly_max}"
        return ""
    
    def clean_member_since(data_dict):
        """Get clean member since date"""
        member_since = data_dict.get('client_member_since') or data_dict.get('buyer_company_contractDate')
        if member_since:
            try:
                # If it's a timestamp, convert it
                if isinstance(member_since, str) and ('T' in member_since or member_since.endswith('Z')):
                    from datetime import datetime
                    dt = datetime.fromisoformat(member_since.replace('Z', '+00:00'))
                    return dt.strftime('%B %Y')  # e.g., "March 2019"
                return str(member_since)
            except:
                return str(member_since) if member_since else ""
        return ""
    
    # Create formatted data with EXACT column names as requested
    formatted_data = {
        "Job Title": get_clean_value('title'),
        "Job scoring": "",  # Not extracted - leaving empty as requested
        "Job link": get_clean_value('url'),
        "Job Description": get_clean_value('description'),
        "Category": get_clean_value('categoryGroup_name') or get_clean_value('category'),
        "Scope": "Fixed-price" if data.get('type') == 'Fixed-price' else "Hourly" if data.get('type') == 'Hourly' else get_clean_value('type'),
        "Project Length": get_clean_value('duration'),
        "Hourly commitment": get_clean_value('hourly_commitment'),
        "Experience Level": get_clean_value('level'),
        "Hourly Rate": clean_hourly_rate(data),
        "Skills and Expertise Keywords": clean_skills(data.get('skills')),
        "Industry": get_clean_value('client_industry'),
        "Country": get_clean_value('client_country'),
        "City": get_clean_value('buyer_location_city'),
        "Member since": clean_member_since(data),
        "Amount spent": get_clean_value('client_total_spent'),
        "Active hires": get_clean_value('client_hires'),
        "Proposals": get_clean_value('applicants'),
        "Interviewing": get_clean_value('clientActivity_totalInvitedToInterview'),
        "Invite Sent": get_clean_value('clientActivity_invitationsSent'),
        "Unanswered Invites": get_clean_value('clientActivity_unansweredInvites'),
        "company size": get_clean_value('client_company_size'),
        "Publish time": clean_date_time(data.get('ts_publish') or data.get('ts_create')),
    }
    
    return formatted_data

def _format_hourly_rate(data: dict) -> str:
    """Format hourly rate range or return N/A"""
    min_rate = data.get('hourly_min')
    max_rate = data.get('hourly_max')
    
    if min_rate and max_rate:
        return f"${min_rate}-${max_rate}/hr"
    elif min_rate:
        return f"${min_rate}+/hr"
    elif max_rate:
        return f"Up to ${max_rate}/hr"
    else:
        return "N/A"

def _format_skills(skills_data) -> str:
    """Format skills list as comma-separated string or return N/A"""
    if not skills_data:
        return "N/A"
    
    if isinstance(skills_data, list):
        # Handle list of skill dictionaries or strings
        skill_names = []
        for skill in skills_data:
            if isinstance(skill, dict):
                skill_names.append(skill.get('name', str(skill)))
            else:
                skill_names.append(str(skill))
        return ", ".join(skill_names) if skill_names else "N/A"
    
    return str(skills_data)

def _format_date(timestamp) -> str:
    """Format timestamp to readable date or return N/A"""
    if not timestamp:
        return "N/A"
    
    try:
        from datetime import datetime, timedelta
        
        # Handle different timestamp formats
        if isinstance(timestamp, str):
            # Handle relative dates like "2 hours ago", "3 days ago"
            if "ago" in timestamp.lower():
                now = datetime.now()
                if "hour" in timestamp:
                    return now.strftime("%Y-%m-%d")  # Same day
                elif "day" in timestamp:
                    match = re.search(r'(\d+)', timestamp)
                    if match:
                        days_ago = int(match.group(1))
                        date = now - timedelta(days=days_ago)
                        return date.strftime("%Y-%m-%d")
                elif "week" in timestamp:
                    match = re.search(r'(\d+)', timestamp)
                    if match:
                        weeks_ago = int(match.group(1))
                        date = now - timedelta(weeks=weeks_ago)
                        return date.strftime("%Y-%m-%d")
                elif "month" in timestamp:
                    # Approximate months as 30 days
                    match = re.search(r'(\d+)', timestamp)
                    if match:
                        months_ago = int(match.group(1))
                        date = now - timedelta(days=months_ago * 30)
                        return date.strftime("%Y-%m-%d")
                return now.strftime("%Y-%m-%d")  # Default to today
            
            # Handle formatted dates like "October 27, 2023"
            try:
                # Try common date formats
                for fmt in ["%B %d, %Y", "%b %d, %Y", "%Y-%m-%d", "%m/%d/%Y"]:
                    try:
                        dt = datetime.strptime(timestamp, fmt)
                        return dt.strftime("%Y-%m-%d")
                    except ValueError:
                        continue
            except:
                pass
            
            # Try parsing ISO format
            try:
                dt = datetime.fromisoformat(timestamp.replace('Z', '+00:00'))
                return dt.strftime("%Y-%m-%d")
            except:
                pass
                
        elif isinstance(timestamp, (int, float)):
            # Handle Unix timestamp (seconds or milliseconds)
            if timestamp > 1e10:  # Likely milliseconds
                timestamp = timestamp / 1000
            dt = datetime.fromtimestamp(timestamp)
            return dt.strftime("%Y-%m-%d")
        
        return "N/A"
    except:
        return "N/A"

def _format_time(timestamp) -> str:
    """Format timestamp to readable time or return N/A"""
    if not timestamp:
        return "N/A"
    
    try:
        # Handle different timestamp formats
        if isinstance(timestamp, str):
            from datetime import datetime
            dt = datetime.fromisoformat(timestamp.replace('Z', '+00:00'))
        elif isinstance(timestamp, (int, float)):
            from datetime import datetime
            if timestamp > 1e10:  # Likely milliseconds
                timestamp = timestamp / 1000
            dt = datetime.fromtimestamp(timestamp)
        else:
            return "N/A"
        
        return dt.strftime("%H:%M:%S")
    except:
        return "N/A"

def _calculate_hiring_percentage(data: dict) -> str:
    """Calculate hiring percentage from available data or return N/A"""
    jobs_posted = data.get('buyer_jobs_postedCount', 0)
    jobs_with_hires = data.get('buyer_stats_totalJobsWithHires', 0)
    
    if jobs_posted and jobs_posted > 0:
        try:
            percentage = (jobs_with_hires / jobs_posted) * 100
            return f"{percentage:.1f}%"
        except:
            return "N/A"
    
    return "N/A"

def _format_currency(amount) -> str:
    """Format currency amount or return N/A"""
    if not amount:
        return "N/A"
    
    try:
        # Handle string amounts that might have currency symbols
        if isinstance(amount, str):
            # Remove currency symbols and extract number
            import re
            number = re.search(r'[\d,]+\.?\d*', amount.replace(',', ''))
            if number:
                amount = float(number.group())
            else:
                return "N/A"
        
        return f"${amount:,.2f}"
    except:
        return str(amount)

def _determine_job_scope(data: dict) -> str:
    """Determine job scope (Fixed-price, Hourly, or contract type)"""
    # Check explicit type field first
    job_type = data.get('type', '').lower()
    if 'fixed' in job_type or 'price' in job_type:
        return "Fixed-price"
    elif 'hourly' in job_type:
        return "Hourly"
    
    # Check budget information
    has_fixed_budget = bool(data.get('fixed_budget_amount'))
    has_hourly_rates = bool(data.get('hourly_min') or data.get('hourly_max'))
    
    if has_fixed_budget and not has_hourly_rates:
        return "Fixed-price"
    elif has_hourly_rates and not has_fixed_budget:
        return "Hourly"
    elif has_fixed_budget and has_hourly_rates:
        return "Both"
    
    # Check contract-to-hire
    if data.get('isContractToHire'):
        return "Contract-to-hire"
    
    return "N/A"

def _determine_if_hourly(data: dict) -> str:
    """Determine if job accepts hourly work"""
    # Check explicit indicators
    if data.get('hourly_min') or data.get('hourly_max'):
        return "Yes"
    
    job_type = data.get('type', '').lower()
    if 'hourly' in job_type:
        return "Yes"
    elif 'fixed' in job_type:
        return "No"
    
    return "N/A"

def _extract_missing_csv_fields(job_details_div, data: dict, soup) -> None:
    """
    Extract additional fields specifically needed for the custom CSV format.
    This function focuses on fields that might not be captured in the main extraction.
    """
    
    # Extract sub-category if not already found
    if not data.get('category'):
        # Try to find category from breadcrumbs or navigation
        breadcrumb = soup.find('nav', {'aria-label': 'breadcrumb'}) or soup.find('ol', class_='breadcrumb')
        if breadcrumb:
            links = breadcrumb.find_all('a')
            if len(links) > 1:  # Skip "Browse Jobs" and get actual category
                data['category'] = links[-1].get_text(strip=True)
    
    # Enhanced timestamp extraction
    if not data.get('ts_create') and not data.get('ts_publish'):
        # Look for "Posted" text patterns
        posted_patterns = [
            r'Posted\s+(\w+\s+\d+,\s+\d+)',  # "Posted October 27, 2023"
            r'Posted\s+(\d+\s+\w+\s+ago)',   # "Posted 2 hours ago"
            r'(\d+\s+\w+\s+ago)',            # "2 hours ago"
        ]
        
        page_text = soup.get_text()
        for pattern in posted_patterns:
            match = re.search(pattern, page_text, re.IGNORECASE)
            if match:
                date_text = match.group(1)
                data['posting_date_text'] = date_text
                # Convert relative dates to ISO format for ts_publish
                try:
                    from datetime import datetime, timedelta
                    now = datetime.now()
                    if "ago" in date_text.lower():
                        if "hour" in date_text:
                            parsed_date = now
                        elif "day" in date_text:
                            days_match = re.search(r'(\d+)', date_text)
                            if days_match:
                                days_ago = int(days_match.group(1))
                                parsed_date = now - timedelta(days=days_ago)
                            else:
                                parsed_date = now
                        elif "week" in date_text:
                            weeks_match = re.search(r'(\d+)', date_text)
                            if weeks_match:
                                weeks_ago = int(weeks_match.group(1))
                                parsed_date = now - timedelta(weeks=weeks_ago)
                            else:
                                parsed_date = now
                        else:
                            parsed_date = now
                        data['ts_publish'] = parsed_date.isoformat() + 'Z'
                    else:
                        # Try to parse absolute dates
                        for fmt in ["%B %d, %Y", "%b %d, %Y"]:
                            try:
                                parsed_date = datetime.strptime(date_text, fmt)
                                data['ts_publish'] = parsed_date.isoformat() + 'Z'
                                break
                            except ValueError:
                                continue
                except Exception:
                    pass
                break
    
    # Extract total hired from job activity (if not already extracted)
    if not data.get('clientActivity_totalHired'):
        hired_patterns = [
            r'(\d+)\s+hired',
            r'hired\s+(\d+)',
            r'(\d+)\s+freelancer.?\s+hired'
        ]
        
        if job_details_div:
            job_text = job_details_div.get_text()
            for pattern in hired_patterns:
                match = re.search(pattern, job_text, re.IGNORECASE)
                if match:
                    data['clientActivity_totalHired'] = int(match.group(1))
                    break
    
    # Enhanced client industry extraction
    if not data.get('client_industry'):
        # Look for industry information in client details
        industry_selectors = [
            'span[data-qa="client-industry"]',
            'div[data-qa="client-company-profile-industry"]',
            'strong[data-qa="client-company-profile-industry"]'
        ]
        
        for selector in industry_selectors:
            industry_elem = soup.select_one(selector)
            if industry_elem:
                data['client_industry'] = industry_elem.get_text(strip=True)
                break
    
    # Enhanced company size extraction
    if not data.get('client_company_size'):
        # Look for company size patterns
        size_patterns = [
            r'(\d+[-–]\d+\s+employees?)',
            r'(\d+\+?\s+employees?)',
            r'(Startup|Small|Medium|Large|Enterprise)',
            r'(Self-employed|Freelancer)'
        ]
        
        if job_details_div:
            job_text = job_details_div.get_text()
            for pattern in size_patterns:
                match = re.search(pattern, job_text, re.IGNORECASE)
                if match:
                    data['client_company_size'] = match.group(1)
                    break
    
    # Extract client total spent (enhanced)
    if not data.get('client_total_spent'):
        # Look for spending patterns
        spending_patterns = [
            r'\$([0-9,]+\.?\d*)\s+total spent',
            r'total spent:\s*\$([0-9,]+\.?\d*)',
            r'spent\s+\$([0-9,]+\.?\d*)'
        ]
        
        if job_details_div:
            job_text = job_details_div.get_text()
            for pattern in spending_patterns:
                match = re.search(pattern, job_text, re.IGNORECASE)
                if match:
                    # Convert string to number
                    amount_str = match.group(1).replace(',', '')
                    try:
                        data['client_total_spent'] = float(amount_str)
                    except ValueError:
                        data['client_total_spent'] = amount_str
                    break
    
    # Extract client rating (enhanced)
    if not data.get('client_rating'):
        # Look for rating patterns
        rating_patterns = [
            r'(\d+\.\d+)\s*★',
            r'(\d+\.\d+)\s+star',
            r'(\d+\.\d+)\s+rating',
            r'★\s*(\d+\.\d+)'
        ]
        
        if job_details_div:
            job_text = job_details_div.get_text()
            for pattern in rating_patterns:
                match = re.search(pattern, job_text)
                if match:
                    try:
                        data['client_rating'] = float(match.group(1))
                    except ValueError:
                        pass
                    break
    
    # Extract number of reviews (enhanced)
    if not data.get('client_reviews'):
        # Look for review count patterns
        review_patterns = [
            r'(\d+)\s+review',
            r'(\d+)\s+rating',
            r'based on\s+(\d+)\s+review'
        ]
        
        if job_details_div:
            job_text = job_details_div.get_text()
            for pattern in review_patterns:
                match = re.search(pattern, job_text, re.IGNORECASE)
                if match:
                    review_count = match.group(1)
                    data['client_reviews'] = f"{review_count} reviews"
                    break
    
    # Extract proposals/applicants (enhanced)
    if not data.get('applicants'):
        # Look for proposal/applicant patterns
        proposal_patterns = [
            r'(\d+)\s+proposal',
            r'(\d+)\s+applicant',
            r'(\d+)\s+freelancer.?\s+applied'
        ]
        
        if job_details_div:
            job_text = job_details_div.get_text()
            for pattern in proposal_patterns:
                match = re.search(pattern, job_text, re.IGNORECASE)
                if match:
                    data['applicants'] = int(match.group(1))
                    break
    
    # Extract member since date (enhanced)
    if not data.get('buyer_company_contractDate') and not data.get('client_member_since'):
        # Look for "Member since" patterns
        member_since_patterns = [
            r'Member since\s+([A-Za-z]{3}\s+\d{1,2},?\s+\d{4})',
            r'Member since\s+([A-Za-z]+\s+\d{4})',
            r'Joined\s+([A-Za-z]{3}\s+\d{1,2},?\s+\d{4})',
            r'Joined\s+([A-Za-z]+\s+\d{4})'
        ]
        
        if job_details_div:
            job_text = job_details_div.get_text()
            for pattern in member_since_patterns:
                match = re.search(pattern, job_text, re.IGNORECASE)
                if match:
                    data['client_member_since'] = match.group(1)
                    break
    
    # Extract hours worked and active status
    if not data.get('client_hours_worked') or not data.get('client_active_status'):
        # Look for patterns like "70 hours, 13 active"
        hours_active_patterns = [
            r'(\d+)\s+hours?,\s+(\d+)\s+active',
            r'(\d+)\s+hrs?,\s+(\d+)\s+active',
            r'(\d+)\s+hours?\s+worked,\s+(\d+)\s+active'
        ]
        
        if job_details_div:
            job_text = job_details_div.get_text()
            for pattern in hours_active_patterns:
                match = re.search(pattern, job_text, re.IGNORECASE)
                if match:
                    data['client_hours_worked'] = int(match.group(1))
                    data['client_active_status'] = int(match.group(2))
                    break
    
    # Extract contract-to-hire opportunity details
    if not data.get('contract_to_hire_details'):
        # Look for contract-to-hire opportunity text
        contract_patterns = [
            r'(Contract-to-hire opportunity[^.]*\.)',
            r'(This lets talent know that this job could become full time[^.]*\.)',
            r'(Potential opportunity for this to be longer term or full time[^.]*\.)'
        ]
        
        if job_details_div:
            job_text = job_details_div.get_text()
            for pattern in contract_patterns:
                match = re.search(pattern, job_text, re.IGNORECASE)
                if match:
                    data['contract_to_hire_details'] = match.group(1).strip()
                    break
    
    # Extract hourly commitment information
    if not data.get('hourly_commitment'):
        # Look for hourly commitment patterns like "More than 30 hrs/week", "Less than 30 hrs/week", etc.
        hourly_commitment_patterns = [
            r'(More than \d+ hrs?/week)',
            r'(Less than \d+ hrs?/week)',
            r'(\d+-\d+ hrs?/week)',
            r'(\d+ hrs?/week)',
            r'(Part-time)',
            r'(Full-time)',
            r'(As needed)',
            r'(Flexible hours)'
        ]
        
        if job_details_div:
            job_text = job_details_div.get_text()
            for pattern in hourly_commitment_patterns:
                match = re.search(pattern, job_text, re.IGNORECASE)
                if match:
                    data['hourly_commitment'] = match.group(1).strip()
                    break
    
    # Extract workload/time commitment from nuxt data if available
    if not data.get('hourly_commitment') and nuxt_data:
        try:
            # Get nuxt_job from the data structure
            job_details = nuxt_data.get('state', {}).get('jobDetails', {})
            if 'workload' in job_details:
                workload = job_details['workload']
                if workload:
                    data['hourly_commitment'] = workload
            elif 'timeCommitment' in job_details:
                time_commitment = job_details['timeCommitment']
                if time_commitment:
                    data['hourly_commitment'] = time_commitment
        except:
            pass
    
    # Extract hourly commitment from qualifications minHoursWeek
    if not data.get('hourly_commitment') and data.get('qualifications'):
        try:
            qualifications = data.get('qualifications')
            if isinstance(qualifications, dict) and 'minHoursWeek' in qualifications:
                min_hours = qualifications['minHoursWeek']
                if min_hours:
                    if min_hours >= 40:
                        data['hourly_commitment'] = "More than 30 hrs/week"
                    elif min_hours >= 30:
                        data['hourly_commitment'] = "30+ hrs/week"
                    elif min_hours >= 20:
                        data['hourly_commitment'] = "20-30 hrs/week"
                    else:
                        data['hourly_commitment'] = "Less than 20 hrs/week"
        except:
            pass
    
    # Enhanced company size extraction with more specific patterns
    if not data.get('client_company_size'):
        # Look for more specific company size patterns like in the screenshot
        enhanced_size_patterns = [
            r'(Mid-sized company \(\d+-\d+ people\))',
            r'(Small company \(\d+-\d+ people\))',
            r'(Large company \(\d+\+ people\))',
            r'(Startup \(\d+-\d+ people\))',
            r'(\d+-\d+ people)',
            r'(\d+\+ people)'
        ]
        
        if job_details_div:
            job_text = job_details_div.get_text()
            for pattern in enhanced_size_patterns:
                match = re.search(pattern, job_text, re.IGNORECASE)
                if match:
                    data['client_company_size'] = match.group(1)
                    break
    
    # Extract phone verification status (enhanced)
    if not data.get('phone_verified'):
        # Look for phone verification indicators
        phone_patterns = [
            r'Phone verified',
            r'Phone number verified',
            r'✓.*phone',
            r'phone.*verified'
        ]
        
        if job_details_div:
            job_text = job_details_div.get_text()
            for pattern in phone_patterns:
                match = re.search(pattern, job_text, re.IGNORECASE)
                if match:
                    data['phone_verified'] = True
                    break
    
    # Extract local time information (enhanced)
    if not data.get('buyer_location_localTime'):
        # Look for local time patterns like "4:42 AM"
        time_patterns = [
            r'(\d{1,2}:\d{2}\s*[AP]M)',
            r'(\d{1,2}:\d{2})',
            r'Local time:\s*(\d{1,2}:\d{2}\s*[AP]M)'
        ]
        
        if job_details_div:
            job_text = job_details_div.get_text()
            for pattern in time_patterns:
                match = re.search(pattern, job_text, re.IGNORECASE)
                if match:
                    data['buyer_location_localTime'] = match.group(1)
                    break

def playwright_cookies_to_requests(cookies):
    """
    Convert Playwright cookies to a RequestsCookieJar.

    :param cookies: List of cookies from Playwright context
    :type cookies: list[dict]
    :return: RequestsCookieJar containing the cookies
    :rtype: requests.cookies.RequestsCookieJar
    """
    jar = requests.cookies.RequestsCookieJar()
    for cookie in cookies:
        jar.set(cookie['name'], cookie['value'], domain=cookie['domain'], path=cookie['path'])
    return jar

async def get_requests_session_from_playwright(context, page, max_retries=3, retry_delay=1):
    """
    Extract cookies and user-agent from Playwright context and page, and build a requests.Session.
    Retries user-agent extraction if the execution context is destroyed.

    :param context: Playwright BrowserContext object
    :type context: BrowserContext
    :param page: Playwright Page object
    :type page: Page
    :param max_retries: Maximum number of retries for user-agent extraction if execution context is destroyed (default: 3)
    :type max_retries: int
    :param retry_delay: Delay in seconds between retries (default: 1)
    :type retry_delay: int
    :return: requests.Session object with cookies and user-agent set
    :rtype: requests.Session
    """
    cookies = await context.cookies()
    user_agent = None
    for attempt in range(1, max_retries + 1):
        try:
            user_agent = await page.evaluate("() => navigator.userAgent")
            break
        except Exception as e:
            if "Execution context was destroyed" in str(e):
                logger.warning(f"Attempt {attempt}: Execution context destroyed while getting user-agent. Retrying...")
                await asyncio.sleep(retry_delay)
                if attempt == max_retries:
                    logger.error("Failed to get user-agent after multiple retries due to navigation/context loss. Using fallback user-agent.")
                    user_agent = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/138.0.0.0 Safari/537.36"
            else:
                logger.error(f"Unexpected error while getting user-agent: {e}. Using fallback user-agent.")
                user_agent = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/138.0.0.0 Safari/537.36"
                break
    if not user_agent:
        user_agent = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/138.0.0.0 Safari/537.36"
    session = requests.Session()
    session.cookies = playwright_cookies_to_requests(cookies)
    session.headers.update({'User-Agent': user_agent})
    return session


def get_job_urls_requests(session, search_querys, search_urls, limit=50):
    """
    For each search query and URL, use requests to fetch the page and extract job URLs.

    :param session: requests.Session object with cookies and headers set
    :type session: requests.Session
    :param search_querys: List of search query strings
    :type search_querys: list[str]
    :param search_urls: List of Upwork search URLs corresponding to the queries
    :type search_urls: list[str]
    :param limit: Maximum number of job URLs to extract per query
    :type limit: int, optional
    :return: Dictionary mapping each query to a list of job URLs
    :rtype: dict[str, list[str]]
    """
    search_results = {}
    for query, base_url in zip(search_querys, search_urls):
        all_hrefs = []
        pages_needed = (limit + 49) // 50
        jobs_from_last_page = limit % 50 or 50
        for page_num in range(1, pages_needed + 1):
            url = f"{base_url}&page={page_num}" if page_num > 1 else base_url
            try:
                resp = session.get(url, timeout=30)
                resp.raise_for_status()
                html = resp.text
                soup = BeautifulSoup(html, 'html.parser')
                articles = soup.find_all('article')
                page_hrefs = []
                for i, article in enumerate(articles):
                    a_tag = article.find('a', attrs={'data-test': 'job-tile-title-link UpLink'})
                    if not a_tag:
                        for a in article.find_all('a', href=True):
                            if '/jobs/' in a['href'] and '~' in a['href']:
                                a_tag = a
                                break
                    if a_tag and a_tag.has_attr('href'):
                        href = a_tag['href']
                        # Skip non-job links like "Explore similar jobs"
                        link_text = a_tag.get_text(strip=True).lower()
                        if 'explore' in link_text or 'similar' in link_text:
                            continue
                        match = re.search(r'~([0-9a-zA-Z]+)', href)
                        if match:
                            job_id = match.group(0)
                            job_url = f"https://www.upwork.com/jobs/{job_id}"
                            page_hrefs.append(job_url)
                logger.debug(f"Found {len(page_hrefs)} jobs on page {page_num} for query '{query}'")
                if page_num == pages_needed:
                    page_hrefs = page_hrefs[:jobs_from_last_page]
                all_hrefs.extend(page_hrefs)
                if len(all_hrefs) >= limit:
                    all_hrefs = all_hrefs[:limit]
                    break
            except Exception as e:
                logger.exception(f"[requests] Skipping page {page_num} due to navigation failures: {e}")
                continue
        search_results[query] = all_hrefs
    logger.debug(f"[requests] Search results: {search_results}\n")
    return search_results


def fetch_job_detail(session, url, credentials_provided):
    """
    Fetch job detail page and extract job attributes.

    :param session: requests.Session object with cookies and headers set
    :type session: requests.Session
    :param url: URL of the job detail page
    :type url: str
    :param credentials_provided: Whether Upwork credentials are provided (affects restricted fields)
    :type credentials_provided: bool
    :return: Dictionary of job attributes, or None if failed
    :rtype: dict or None
    """
    try:
        logger.debug(f"[requests] Processing URL: {url}")
        resp = session.get(url, timeout=30)
        resp.raise_for_status()
        html = resp.text
        job_id_match = re.search(r'~([0-9a-zA-Z]+)', url)
        job_id = job_id_match.group(1) if job_id_match else "0"
        job_data = extract_job_attributes_from_html(html, job_id, credentials_provided)
        flat = {"job_id": job_id, "url": url}
        if job_data[job_id] is None:
            return None
        flat.update(job_data[job_id])
        
        # COMMENTED OUT: Extract and integrate review data as columns
        # NOTE: Review extraction is temporarily disabled for debugging
        # To re-enable: uncomment below and rename function back to extract_reviews_as_job_columns
        # review_data = extract_reviews_as_job_columns_DISABLED(html, job_id)
        # flat.update(review_data)
        
        return flat
    except Exception:
        logger.debug(f"[requests] Failed to process {url}")
        return None

def browser_worker_requests(session, job_urls, credentials_provided, max_workers=20):
    """
    Fetch job details in parallel using ThreadPoolExecutor for speed.

    :param session: requests.Session object with cookies and headers set
    :type session: requests.Session
    :param job_urls: List of job detail page URLs to fetch
    :type job_urls: list[str]
    :param credentials_provided: Whether Upwork credentials are provided (affects restricted fields)
    :type credentials_provided: bool
    :param max_workers: Maximum number of worker threads to use
    :type max_workers: int, optional
    :return: List of job attribute dictionaries
    :rtype: list[dict]
    """
    job_attributes = []
    with concurrent.futures.ThreadPoolExecutor(max_workers=max_workers) as executor:
        futures = [
            executor.submit(fetch_job_detail, session, url, credentials_provided)
            for url in job_urls
        ]
        for future in concurrent.futures.as_completed(futures):
            result = future.result()
            if result:
                job_attributes.append(result)
    return job_attributes


async def main(jsonInput: dict) -> list[dict]:
    """
    Main entry point for the Upwork Job Scraper. Orchestrates browser setup, login, job search, and extraction.

    :param jsonInput: Input dictionary containing credentials, search, and general parameters
    :type jsonInput: dict
    :return: List of job attribute dictionaries
    :rtype: list[dict]
    """
    logger.info("🏁 Starting Upwork Job Scraper...")
    
    # Log environment info for debugging
    is_railway = bool(os.environ.get("RAILWAY_ENVIRONMENT"))
    logger.info(f"🌍 Running in {'Railway Cloud' if is_railway else 'Local'} environment")
    
    # log the current time
    start_time = time.time()

    # FORCED LOGIN - Always use hardcoded credentials
    # Override any input credentials with hardcoded ones
    username = "javidsajid719@gmail.com"
    password = "Heaven@200"
    
    # Always enable login with hardcoded credentials
    credentials_for_login = True
    # For data extraction, always extract all fields (no credential restriction)
    credentials_provided = True  # Always extract all available fields
    
    # Mask the password in logs for security
    masked_password = password[:2] + "*" * (len(password) - 4) + password[-2:] if len(password) > 4 else "*" * len(password)
    logger.info(f"🔐 FORCED LOGIN enabled for user: {username} (password: {masked_password})")
    
    # Basic email validation for username
    if "@" not in username or "." not in username:
        logger.warning("⚠️ Username doesn't appear to be a valid email address")
    # Extract search params
    search_params = jsonInput.get('search', {})

    # If still not present, fallback to defaults
    if not search_params:
        search_params = {}
    # Extract general params
    general_params = jsonInput.get('general', {})
    # Always save CSV locally as requested
    save_csv = True

    # Normalize search params and get limit
    buffer = 20
    normalized_search_params, limit = normalize_search_params(search_params, credentials_provided, buffer)

    # Build search URL using the function
    logger.info("🏗️  Building search URL...")
    search_url = build_upwork_search_url(normalized_search_params)
    logger.info(f"🔗 Search URL: {search_url}")
    
    # Debug: Show which worldwide parameters are being used
    worldwide_params = []
    for param in ['contractor_location', 'location_filter', 'geo_filter', 'any_location', 'no_location_restriction', 'worldwide', 'global', 'location', 'country', 'clientLocation', 'freelancerLocation', 'location_check', 'localMarket']:
        if param in normalized_search_params:
            worldwide_params.append(f"{param}={normalized_search_params[param]}")
    
    if worldwide_params:
        logger.info(f"🌍 Worldwide parameters active: {', '.join(worldwide_params)}")
    else:
        logger.warning("⚠️  No worldwide parameters found - this may cause US-only results!")
    
    logger.debug(f"Full normalized params: {normalized_search_params}")

    # Visit Upwork login page
    login_url = "https://www.upwork.com/ab/account-security/login"

    NUM_DETAIL_WORKERS = 25

    search_queries = [search_params.get('query', search_params.get('search_any', 'search'))]
    search_urls = [search_url]
    # Only one browser for login/captcha
    async with AsyncCamoufox(headless=True, geoip=False, humanize=True, i_know_what_im_doing=True, config={'forceScopeAccess': True}, disable_coop=True) as browser:
        logger.info("🌐 Creating browser/context/page for login...")
        try:
            context = await browser.new_context()
            page = await context.new_page()
        except Exception as e:
            logger.error(f"⚠️ Error creating browser: {e}")
            sys.exit(1)
        try:
            logger.info("🔒 Solving Captcha (no login)...")
            page, context = await login_and_solve(page, context, username, password, search_url, login_url, credentials_for_login)
        except Exception as e:
            logger.error(f"⚠️ Error logging in: {e}")
            sys.exit(1)
        # Extract cookies and user-agent, build requests session
        session = await get_requests_session_from_playwright(context, page)
    # Use requests for all scraping
    try:
        logger.info("💼 Getting Related Jobs...")
        job_urls_dict = get_job_urls_requests(session, search_queries, search_urls, limit=limit)
        # Flatten all job URLs from all search queries
        job_urls = []
        for query, urls in job_urls_dict.items():
            logger.debug(f"Query '{query}' found {len(urls)} job URLs")
            job_urls.extend(urls)
        logger.debug(f"Got {len(job_urls)} job URLs.")
    except Exception as e:
        logger.error(f"⚠️ Error getting jobs: {e}")
        sys.exit(1)
    # Process jobs with requests
    try:
        logger.info(f"🏢 Getting Job Attributes for {len(job_urls)} jobs with requests...")
        logger.debug(f"Sample job URLs: {job_urls[:3]}")  # Log first 3 URLs for debugging
        job_attributes = browser_worker_requests(session, job_urls, credentials_provided, max_workers=NUM_DETAIL_WORKERS)
        logger.debug(f"Successfully extracted {len(job_attributes)} job records")
        
        # Debug: Check location requirements in the first few jobs
        if job_attributes:
            logger.info("🌍 Analyzing location requirements in job results...")
            us_only_count = 0
            worldwide_count = 0
            
            for i, job in enumerate(job_attributes[:5]):  # Check first 5 jobs
                job_title = job.get('title', 'Unknown')
                description = job.get('description', '')
                
                # Look for location indicators in description
                if any(phrase in description.lower() for phrase in ['us only', 'united states only', 'freelancers located in the u.s.', 'usa only']):
                    us_only_count += 1
                    logger.debug(f"Job {i+1}: '{job_title[:50]}...' - US-only requirement detected")
                elif any(phrase in description.lower() for phrase in ['worldwide', 'international', 'any location', 'remote anywhere']):
                    worldwide_count += 1
                    logger.debug(f"Job {i+1}: '{job_title[:50]}...' - Worldwide availability detected")
                else:
                    logger.debug(f"Job {i+1}: '{job_title[:50]}...' - No clear location requirement")
            
            if us_only_count > 0:
                logger.warning(f"⚠️  Found {us_only_count} US-only jobs in sample - worldwide parameters may not be working")
            if worldwide_count > 0:
                logger.info(f"✅ Found {worldwide_count} worldwide jobs in sample - parameters working!")
                
    except Exception as e:
        logger.error(f"⚠️ Error getting job attributes: {e}")
        sys.exit(1)
    # FIXED: Less strict filtering - only filter out completely empty jobs
    # Allow jobs with some missing fields but require at least title or description
    # Also filter out jobs with placeholder titles that indicate non-job content
    logger.debug(f"Before filtering: {len(job_attributes)} job records")
    original_count = len(job_attributes)
    job_attributes = [
        job for job in job_attributes 
        if job is not None and (job.get('title') or job.get('description'))
        and not (job.get('title', '').lower().startswith('explore similar'))
        and job.get('title', '') != "Explore similar jobs on Upwork"
    ]
    filtered_count = len(job_attributes)
    logger.debug(f"After filtering: {filtered_count} job records (removed {original_count - filtered_count})")
    
    # Trim to the original limit
    final_limit = limit - buffer
    logger.debug(f"Applying final limit: {final_limit} (limit: {limit}, buffer: {buffer})")
    job_attributes = job_attributes[:final_limit]
    logger.info(f"📊 Final result: {len(job_attributes)} jobs will be returned")
    # Log job data summary for Railway deployment
    if is_railway:
        logger.info(f"🚀 Railway: Processing {len(job_attributes)} jobs...")
        for i, item in enumerate(job_attributes[:3]):  # Log first 3 jobs for debugging
            field_count = len(item.keys())
            sample_fields = list(item.keys())[:10]  # Show first 10 fields
            logger.debug(f"Job {i+1} has {field_count} fields: {sample_fields}...")
            
            # Log presence of key fields we expect
            key_fields = ['client_country', 'client_industry', 'client_company_size', 'buyer_jobs_postedCount', 
                         'client_total_spent', 'buyer_avgHourlyJobsRate_amount', 'applicants', 'skills']
            present_fields = [f for f in key_fields if f in item and item[f] is not None]
            missing_fields = [f for f in key_fields if f not in item or item[f] is None]
            logger.debug(f"Job {i+1} key fields present: {present_fields}")
            if missing_fields:
                logger.warning(f"Job {i+1} key fields missing/null: {missing_fields}")
    if save_csv:
        # Ensure output directory exists
        os.makedirs('data/jobs/csv', exist_ok=True)
        
        # CUSTOM CSV FORMAT: Use user's specific column structure
        logger.info("📊 Formatting data for custom CSV structure...")
        custom_formatted_data = [format_job_data_for_custom_csv(job) for job in job_attributes]
        
        # Create DataFrame with exact column order as requested
        column_order = [
            "Job Title", "Job Link", "job_description", "Short-title", "Category", "Sub-Category", 
            "Scope", "Hourly", "Project Length", "Expertise", "Hourly rate", "Payment Verified", 
            "Skills and expertise keywords", "Posting Date", "Posted time", "Posted Date", 
            "Review score", "Nb Job posted", "Hiring %", "Total spent ($)", "Industry", 
            "Company Size", "Avg Hourly rate", "Country", "City", "Proposals", "Interviewing", 
            "Invite sent", "Unanswered invites"
        ]
        
        df = pd.DataFrame(custom_formatted_data, columns=column_order)
        
        # Save with timestamp
        csv_filename = f'data/jobs/csv/upwork_jobs_{datetime.datetime.now().strftime("%Y%m%d_%H%M%S")}.csv'
        df.to_csv(csv_filename, index=False, na_rep='N/A')
        logger.info(f"💾 Custom CSV saved: {csv_filename}")
        
        # OPTIONAL: Also save the original normalized format for backup
        logger.info("📋 Also saving backup with original column names...")
        normalized_job_attributes = [normalize_csv_column_names(job) for job in job_attributes]
        df_backup = pd.DataFrame(normalized_job_attributes)
        df_backup = df_backup.sort_index(axis=1)
        backup_filename = f'data/jobs/csv/backup_original_{datetime.datetime.now().strftime("%Y%m%d_%H%M%S")}.csv'
        df_backup.to_csv(backup_filename, index=False)
        logger.info(f"💾 Backup CSV saved: {backup_filename}")
    end_time = time.time()
    elapsed = end_time - start_time
    logger.info("🏁 Job Fetch Complete!")
    logger.info(f"🎯 Number of results: {len(job_attributes)}")
    minutes = int(elapsed // 60)
    seconds = int(elapsed % 60)
    logger.info(f"🕒 Total run time: {minutes}m {seconds}s ({elapsed:.2f} seconds)")
    return job_attributes


if __name__ == "__main__":
    # set argparse
    parser = argparse.ArgumentParser(description="Upwork Job Scraper")
    parser.add_argument('--jsonInput', type=str, help='JSON string or path to JSON file with credentials and other info')
    args = parser.parse_args()

    # set logger
    logger_obj = Logger(level="DEBUG")
    logger = logger_obj.get_logger()

    # Load credentials/input data from environment variable or argument
    if os.environ.get("jsonInput"):
        json_input_str = os.environ.get("jsonInput")
        try:
            input_data = json.loads(json_input_str)
        except json.JSONDecodeError:
            try:
                # It might be a dict string, so we can use ast.literal_eval
                input_data = ast.literal_eval(json_input_str)
            except (ValueError, SyntaxError) as e:
                logger.error(f"⚠️ Failed to parse jsonInput from environment variable: {e}")
                sys.exit(1)
    # load from argument
    elif args.jsonInput:
        try:
            # Check if it's a file path first
            if os.path.isfile(args.jsonInput):
                with open(args.jsonInput, 'r') as f:
                    input_data = json.load(f)
            else:
                # Try to parse as JSON string
                input_data = json.loads(args.jsonInput)
        except json.JSONDecodeError as e:
            logger.error(f"⚠️ Failed to parse input JSON: {e}")
            sys.exit(1)
        except FileNotFoundError:
            logger.error(f"⚠️ JSON file not found: {args.jsonInput}")
            sys.exit(1)
    
    # Railway deployment mode
    elif os.environ.get("RAILWAY_ENVIRONMENT"):
        logger.info("🚀 Railway deployment mode detected")
        
        # Default configuration for Railway
        input_data = {
            'credentials': {
                'username': 'javidsajid719@gmail.com',
                'password': 'Heaven@200'
            },
            'search': {
                'query': os.environ.get('SEARCH_QUERY', 'developer'),
                'limit': int(os.environ.get('JOB_LIMIT', '50')),
                'worldwide': True
            },
            'general': {
                'save_csv': True,
                'extract_reviews': True
            }
        }
        
        logger.info("🔐 Railway: Using hardcoded credentials for worldwide search")
        logger.info(f"🔍 Railway: Search query: {input_data['search']['query']}")
        logger.info(f"📊 Railway: Job limit: {input_data['search']['limit']}")
        
        # Run the scraper
        result = asyncio.run(main(input_data))
        logger.info(f"✅ Railway: Scraping completed with {len(result)} jobs")
        sys.exit(0)
    # load from config.toml
    else:
        # No json input provided: Interactive terminal mode with enhanced prompts
        print("\n🔍 Upwork Job Scraper - Interactive Mode")
        print("=" * 50)
        
        # Hardcoded login credentials - FORCED LOGIN
        print("\n🔐 LOGIN CONFIGURATION")
        print("-" * 30)
        print("🔓 Authenticated Mode: Enhanced data access (HARDCODED LOGIN)")
        print("")
        print("Enhanced features with login:")
        print("   ✅ Payment verification status")
        print("   ✅ Proposal counts and connects required")
        print("   ✅ Advanced filtering options")
        print("   ✅ Higher rate limits")
        print("")
        
        # Hardcoded credentials - ALWAYS LOGIN
        username = "javidsajid719@gmail.com"
        password = "Heaven@200"
        
        print(f"   ✅ Using hardcoded credentials for: {username}")
        print("   🔐 Login will be attempted during scraping...")
        
        print("\n📋 JOB SEARCH CONFIGURATION")
        print("=" * 50)
        
        # Get search keyword
        query = input("📝 Enter search keyword/job title: ").strip()
        if not query:
            query = "developer"  # default fallback
            print(f"   Using default: '{query}'")
        
        # Get number of jobs to search
        while True:
            try:
                limit_input = input("🔢 How many jobs to scrape? (default: 25): ").strip()
                if not limit_input:
                    limit = 25
                    break
                limit = int(limit_input)
                if limit < 1 or limit > 200:
                    print("   ⚠️  Please enter a number between 1 and 200")
                    continue
                break
            except ValueError:
                print("   ⚠️  Please enter a valid number")
        
        # Get category selection
        print("\n📂 Job Categories (optional):")
        print("1.  Web, Mobile & Software Dev")
        print("2.  AI & Machine Learning") 
        print("3.  Data Science & Analytics")
        print("4.  Design & Creative")
        print("5.  Writing")
        print("6.  Sales & Marketing")
        print("7.  Customer Service")
        print("8.  Admin Support")
        print("9.  Engineering & Architecture")
        print("10. All categories")
        
        category_choice = input("🎯 Select category (1-10, default: 10): ").strip()
        
        categories = []
        if category_choice == "1":
            categories = ["web, mobile & software dev"]
        elif category_choice == "2":
            categories = ["data science & analytics", "ai & machine learning"]
        elif category_choice == "3":
            categories = ["data science & analytics"]
        elif category_choice == "4":
            categories = ["design & creative"]
        elif category_choice == "5":
            categories = ["writing"]
        elif category_choice == "6":
            categories = ["sales & marketing"]
        elif category_choice == "7":
            categories = ["customer service"]
        elif category_choice == "8":
            categories = ["admin support"]
        elif category_choice == "9":
            categories = ["engineering & architecture"]
        # category_choice == "10" or default: no categories (search all)
        
        # Advanced filters
        print("\n🔧 Advanced Filters (optional):")
        advanced_filters = input("📋 Apply advanced filters? (y/n, default: n): ").strip().lower()
        
        search_config = {
            'query': query,
            'limit': limit,
            'category': categories if categories else []
        }
        
        if advanced_filters.startswith('y'):
            print("\n💰 Hourly Rate Filter:")
            hourly_min = input("   💵 Minimum hourly rate (e.g., 25, default: none): ").strip()
            hourly_max = input("   💎 Maximum hourly rate (e.g., 100, default: none): ").strip()
            
            if hourly_min:
                try:
                    search_config['hourly_min'] = int(hourly_min)
                except ValueError:
                    print("   ⚠️  Invalid hourly minimum, skipping")
            if hourly_max:
                try:
                    search_config['hourly_max'] = int(hourly_max)
                except ValueError:
                    print("   ⚠️  Invalid hourly maximum, skipping")
            
            print("\n🏢 Client Filters:")
            print("1. Any number of hires")
            print("2. 1-9 previous hires")
            print("3. 10+ previous hires")
            print("4. Custom range")
            
            hires_choice = input("   👥 Client hires filter (1-4, default: 1): ").strip()
            if hires_choice == "2":
                search_config['hires_min'] = 1
                search_config['hires_max'] = 9
            elif hires_choice == "3":
                search_config['hires_min'] = 10
            elif hires_choice == "4":
                hires_min = input("   📉 Minimum hires (default: 0): ").strip()
                hires_max = input("   📈 Maximum hires (default: unlimited): ").strip()
                if hires_min:
                    try:
                        search_config['hires_min'] = int(hires_min)
                    except ValueError:
                        pass
                if hires_max:
                    try:
                        search_config['hires_max'] = int(hires_max)
                    except ValueError:
                        pass
            
            print("\n🎯 Job Type:")
            print("1. Both hourly and fixed-price")
            print("2. Hourly only")
            print("3. Fixed-price only")
            
            job_type_choice = input("   💼 Job type (1-3, default: 1): ").strip()
            if job_type_choice == "2":
                search_config['hourly'] = True
                search_config['fixed'] = False
            elif job_type_choice == "3":
                search_config['hourly'] = False
                search_config['fixed'] = True
            else:
                search_config['hourly'] = True
                search_config['fixed'] = True
            
            print("\n📊 Sort Order:")
            print("1. Relevance (default)")
            print("2. Newest first")
            print("3. Client total spent")
            print("4. Client rating")
            
            sort_choice = input("   🔄 Sort by (1-4, default: 1): ").strip()
            if sort_choice == "2":
                search_config['sort'] = "newest"
            elif sort_choice == "3":
                search_config['sort'] = "client_total_charge"
            elif sort_choice == "4":
                search_config['sort'] = "client_rating"
            else:
                search_config['sort'] = "relevance"
            
            print("\n🔍 Additional Filters:")
            payment_verified = input("   💳 Payment verified clients only? (y/n, default: n): ").strip().lower()
            if payment_verified.startswith('y'):
                search_config['payment_verified'] = True
        
        print(f"\n✅ Search Configuration:")
        print(f"   🔍 Keyword: '{search_config['query']}'")
        print(f"   📊 Jobs to scrape: {search_config['limit']}")
        
        # Show login status
        if username and password:
            print(f"   🔐 Login: Enabled ({username})")
        else:
            print(f"   🚫 Login: Anonymous mode")
            
        if search_config.get('category'):
            print(f"   📂 Category: {search_config['category'][0].title()}")
        else:
            print(f"   📂 Category: All categories")
        
        if search_config.get('hourly_min') or search_config.get('hourly_max'):
            rate_range = f"${search_config.get('hourly_min', '0')}-${search_config.get('hourly_max', '∞')}/hr"
            print(f"   💰 Hourly rate: {rate_range}")
        
        if search_config.get('hires_min') is not None or search_config.get('hires_max') is not None:
            hires_range = f"{search_config.get('hires_min', 0)}-{search_config.get('hires_max', '∞')} hires"
            print(f"   👥 Client hires: {hires_range}")
        
        if 'hourly' in search_config and 'fixed' in search_config:
            if search_config['hourly'] and not search_config['fixed']:
                print(f"   💼 Job type: Hourly only")
            elif search_config['fixed'] and not search_config['hourly']:
                print(f"   💼 Job type: Fixed-price only")
        
        if search_config.get('sort') and search_config['sort'] != 'relevance':
            print(f"   🔄 Sort: {search_config['sort'].replace('_', ' ').title()}")
        
        if search_config.get('payment_verified'):
            print(f"   💳 Payment verified: Yes")
        
        print(f"   💾 Save CSV: Yes")
        print("\n🚀 Starting search...\n")
        
        input_data = {
            'credentials': {
                'username': username,
                'password': password,
            },
            'search': search_config,
            'general': {
                'save_csv': True,
            }
        }

    logger.debug(f"input_data: {input_data}")
    asyncio.run(main(input_data))
    sys.exit(0)