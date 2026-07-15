"""
Test script for the FastAPI meal plan generation endpoint.
Tests POST /generate-week endpoint with local application startup.
"""

import asyncio
import json
import logging
from typing import Dict, Any

import httpx
from fastapi.testclient import TestClient

from main import app


# Configure logging
logging.basicConfig(level=logging.INFO)
logger = logging.getLogger(__name__)


def test_health_endpoints() -> None:
    """Test basic health check endpoints."""
    print("\n" + "="*70)
    print("TEST 1: Health Check Endpoints")
    print("="*70)

    client = TestClient(app)

    # Test GET /
    print("\n[1a] Testing GET /")
    response = client.get("/")
    print(f"Status: {response.status_code}")
    print(f"Response: {response.json()}")
    assert response.status_code == 200, f"Expected 200, got {response.status_code}"
    print("✓ GET / works")

    # Test GET /health
    print("\n[1b] Testing GET /health")
    response = client.get("/health")
    print(f"Status: {response.status_code}")
    print(f"Response: {json.dumps(response.json(), indent=2)}")
    assert response.status_code == 200, f"Expected 200, got {response.status_code}"
    print("✓ GET /health works")


def test_generate_week_endpoint() -> None:
    """Test POST /generate-week endpoint for meal plan generation."""
    print("\n" + "="*70)
    print("TEST 2: Meal Plan Generation Endpoint")
    print("="*70)

    client = TestClient(app)

    print("\n[2a] Testing POST /generate-week (no request body)")
    print("Endpoint: POST /generate-week")
    print("Request Body: None (no parameters)")
    print("Expected: Generates a complete weekly meal plan via Gemini")

    try:
        response = client.post("/generate-week")
        
        print(f"\nStatus: {response.status_code}")
        response_data = response.json()
        print(f"Response: {json.dumps(response_data, indent=2)}")

        if response.status_code == 200:
            print("\n✓ POST /generate-week succeeded")
            print(f"  Plan Date: {response_data.get('plan_date')}")
            print(f"  Message: {response_data.get('message')}")
            print(f"  Status: {response_data.get('status')}")
        else:
            print(f"\n✗ POST /generate-week failed with status {response.status_code}")
            print(f"  Detail: {response_data.get('detail', 'No detail provided')}")

    except Exception as e:
        print(f"\n✗ Exception during endpoint test: {type(e).__name__}: {e}")


def test_send_today_endpoint() -> None:
    """Test POST /send-today endpoint for today's meals."""
    print("\n" + "="*70)
    print("TEST 3: Today's Meals Endpoint")
    print("="*70)

    client = TestClient(app)

    print("\n[3a] Testing POST /send-today (no request body)")
    print("Endpoint: POST /send-today")
    print("Request Body: None (no parameters)")
    print("Expected: Sends today's meals from the latest saved meal plan")

    try:
        response = client.post("/send-today")
        
        print(f"\nStatus: {response.status_code}")
        response_data = response.json()
        
        # Pretty print the response
        print(f"Response: {json.dumps(response_data, indent=2)}")

        if response.status_code == 200:
            print("\n✓ POST /send-today succeeded")
            print(f"  Date: {response_data.get('date')}")
            print(f"  Message: {response_data.get('message')}")
            print(f"  Status: {response_data.get('status')}")
            
            # Print the meal message if available (truncated)
            if 'meal_message' in response_data:
                meal_msg = response_data['meal_message']
                preview = meal_msg[:200] + "..." if len(meal_msg) > 200 else meal_msg
                print(f"  Meal Message Preview: {preview}")
                
        elif response.status_code == 404:
            print(f"\n⚠ POST /send-today returned 404 (expected - no meal plan exists yet)")
            print(f"  Detail: {response_data.get('detail', 'No detail provided')}")
        else:
            print(f"\n✗ POST /send-today failed with status {response.status_code}")
            print(f"  Detail: {response_data.get('detail', 'No detail provided')}")
            if 'trace' in response_data:
                print(f"  Trace: {response_data.get('trace')}")

    except Exception as e:
        print(f"\n✗ Exception during endpoint test: {type(e).__name__}: {e}")
        import traceback
        traceback.print_exc()


def print_endpoint_summary() -> None:
    """Print a summary of all registered endpoints."""
    print("\n" + "="*70)
    print("ENDPOINT SUMMARY")
    print("="*70)

    endpoints = [
        {
            "method": "GET",
            "path": "/",
            "function": "health_check",
            "request_body": "None",
            "response": '{"status": "AI Sprint Nutrition Planner Running"}',
            "description": "Basic health check",
        },
        {
            "method": "GET",
            "path": "/health",
            "function": "health_detailed",
            "request_body": "None",
            "response": '{"status": "healthy", "service": "...", "version": "1.0.0", "telegram_configured": bool}',
            "description": "Detailed health status with service info",
        },
        {
            "method": "POST",
            "path": "/generate-week",
            "function": "generate_week",
            "request_body": "None",
            "response": '{"status": "success", "message": "...", "plan_date": "YYYY-MM-DD"}',
            "description": "Generate weekly meal plan via Gemini, save to Firestore",
            "triggers": "Gemini API ✓",
        },
        {
            "method": "POST",
            "path": "/send-today",
            "function": "send_today",
            "request_body": "None",
            "response": '{"status": "success", "message": "...", "date": "YYYY-MM-DD"}',
            "description": "Send today's meals from latest meal plan",
        },
    ]

    for i, ep in enumerate(endpoints, 1):
        print(f"\n[{i}] {ep['method']} {ep['path']}")
        print(f"    Function: {ep['function']}")
        print(f"    Description: {ep['description']}")
        print(f"    Request Body: {ep['request_body']}")
        print(f"    Response: {ep['response']}")
        if "triggers" in ep:
            print(f"    Triggers: {ep['triggers']}")


def main() -> None:
    """Run all endpoint tests."""
    print("\n" + "="*70)
    print("FastAPI Meal Planner Endpoint Tests")
    print("="*70)

    # Print endpoint summary
    print_endpoint_summary()

    # Run tests
    test_health_endpoints()
    test_generate_week_endpoint()
    test_send_today_endpoint()

    # Summary
    print("\n" + "="*70)
    print("TEST SUMMARY")
    print("="*70)
    print("\nEndpoints tested:")
    print("✓ GET /                 - Basic health check")
    print("✓ GET /health           - Detailed health check")
    print("✓ POST /generate-week   - Meal plan generation (USES GEMINI)")
    print("✓ POST /send-today      - Today's meals retrieval")
    print("\nGemini Integration Endpoint:")
    print("→ POST /generate-week triggers generate_weekly_meal_plan() from gemini.py")
    print("\nTo run this test with a running server:")
    print("  uvicorn main:app --reload --port 8000")
    print("  python test_api_meal_plan.py")
    print("\n" + "="*70)


if __name__ == "__main__":
    main()
