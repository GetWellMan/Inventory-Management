#!/usr/bin/env python3
"""Test script for quantity inference logic"""

import sys
import os
sys.path.append(os.path.dirname(__file__))

from receipt_processor import ReceiptProcessor

def test_quantity_inference():
    """Test the quantity inference fallback logic"""
    processor = ReceiptProcessor()

    # Test case 1: Repeated item names
    print("=== Test Case 1: Repeated Item Names ===")
    test_lines1 = [
        'Store Name',
        'Apple',
        'Apple',
        'Apple',
        'Banana 20.00',
        'Total 80.00'
    ]

    test_items1 = [
        {'name': 'Apple', 'quantity': 1, 'price': 20.0},
        {'name': 'Apple', 'quantity': 1, 'price': 20.0},
        {'name': 'Apple', 'quantity': 1, 'price': 20.0},
        {'name': 'Banana', 'quantity': 1, 'price': 20.0}
    ]

    print('Before inference:')
    for item in test_items1:
        print(f'  {item["name"]}: qty={item["quantity"]}, price={item["price"]}')

    inferred_items1 = processor._infer_quantities(test_items1, test_lines1)

    print('\nAfter inference:')
    for item in inferred_items1:
        print(f'  {item["name"]}: qty={item["quantity"]}, price={item["price"]}')

    # Test case 2: High price pattern
    print("\n=== Test Case 2: High Price Pattern ===")
    test_lines2 = [
        'Store Name',
        'Regular Item 10.00',
        'Regular Item 10.00',
        'Expensive Item 100.00',
        'Total 130.00'
    ]

    test_items2 = [
        {'name': 'Regular Item', 'quantity': 1, 'price': 10.0},
        {'name': 'Regular Item', 'quantity': 1, 'price': 10.0},
        {'name': 'Expensive Item', 'quantity': 1, 'price': 100.0}
    ]

    print('Before inference:')
    for item in test_items2:
        print(f'  {item["name"]}: qty={item["quantity"]}, price={item["price"]}')

    inferred_items2 = processor._infer_quantities(test_items2, test_lines2)

    print('\nAfter inference:')
    for item in inferred_items2:
        print(f'  {item["name"]}: qty={item["quantity"]}, price={item["price"]}')

    # Test case 3: Subtotal pattern
    print("\n=== Test Case 3: Subtotal Pattern ===")
    test_lines3 = [
        'Store Name',
        'Bulk Candy x 5 = 25.00',
        'Single Item 15.00',
        'Total 40.00'
    ]

    test_items3 = [
        {'name': 'Bulk Candy', 'quantity': 1, 'price': 25.0},
        {'name': 'Single Item', 'quantity': 1, 'price': 15.0}
    ]

    print('Before inference:')
    for item in test_items3:
        print(f'  {item["name"]}: qty={item["quantity"]}, price={item["price"]}')

    inferred_items3 = processor._infer_quantities(test_items3, test_lines3)

    print('\nAfter inference:')
    for item in inferred_items3:
        print(f'  {item["name"]}: qty={item["quantity"]}, price={item["price"]}')

if __name__ == "__main__":
    test_quantity_inference()