# Kentech Data Solutions

A Flask web application for selling monthly data bundles with M-Pesa STK Push integration.

## Features

- 30GB package — Ksh 299
- 50GB package — Ksh 500
- M-Pesa STK push payment flow
- Payment callback handling
- Admin dashboard
- Excel export
- Render deployment support

## Local setup

1. Create a virtual environment:
   python -m venv venv

2. Activate it:
   - Windows: venv\\Scripts\\activate
   - Mac/Linux: source venv/bin/activate

3. Install packages:
   pip install -r requirements.txt

4. Copy environment file:
   cp .env.example .env

5. Fill in Daraja credentials in `.env`

6. Run the app:
   python app.py

## Render deployment

1. Push project to GitHub
2. Create a new Render Web Service
3. Connect your repo
4. Add environment variables from `.env.example`
5. Set `BASE_URL` to your live Render URL
6. Deploy

## Important

Actual bundle delivery is not handled by Daraja alone. After payment confirmation, the system marks the order as `READY_FOR_FULFILLMENT`.
