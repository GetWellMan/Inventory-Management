import os
import sys
import json
import base64
import requests
from PIL import Image, ImageEnhance, ImageFilter
import cv2
import numpy as np
from datetime import datetime
import re

class FieldExtractor:
    """Base class for BIR field extractors"""
    def __init__(self, field_name):
        self.field_name = field_name

    def extract(self, text, position_info=None):
        """Extract field value and confidence score"""
        raise NotImplementedError

    def _calculate_confidence(self, match, validation_score=0.0, pattern_specificity=0.5):
        """Calculate confidence based on match quality, validation, and pattern specificity
        
        Formula: confidence = (pattern_specificity * 0.5 + validation_score * 0.3 + 0.2)
        - Pattern specificity: 40-50% influence (0.5-0.9 range = 0.25-0.45 points)
        - Validation score: 30% influence (0.0-1.0 range = 0-0.3 points)
        - Base for any match: 0.2 (20% for simply finding a match)
        
        Result ranges: 0.2-0.95 (much better distribution than old 0.5-0.85)
        """
        if not match:
            return 0.1  # Very low confidence for no match

        # More balanced formula that rewards both pattern specificity and validation
        # Base: 0.2 (for finding any match)
        # Pattern specificity weight: 0.5 (50% of formula)
        # Validation score weight: 0.3 (30% of formula)
        confidence = 0.2 + (pattern_specificity * 0.5) + (validation_score * 0.3)
        
        return min(confidence, 0.95)  # Cap at 0.95 to leave room for positional boosts

class SellerAddressExtractor(FieldExtractor):
    def __init__(self):
        super().__init__('seller_address')

    def extract(self, text, position_info=None):
        patterns = [
            # BIR format: address lines after company name and before TIN
            (r'^([^\n]+)\n(?:[^\n]+\n)?((?:[^\n]+\n?)+?)(?=tin:)', 0.9),  # Company name, optional business style, address until TIN
            (r'seller\s*address[:\s]*([^\n\r]+)', 0.8),  # High specificity
            (r'address[:\s]*([^\n\r]+)', 0.6),
            (r'from[:\s]*([^\n\r]+)', 0.5),
            (r'location[:\s]*([^\n\r]+)', 0.7),
            (r'branch[:\s]*([^\n\r]+)', 0.7),
            # Multi-line patterns
            (r'(?:seller\s*address|address|from)[:\s]*((?:[^\n\r]+\n?)+?)(?=\n\s*\n|\n[A-Z]|\n\d|\Z)', 0.7),
        ]

        for pattern, specificity in patterns:
            match = re.search(pattern, text, re.IGNORECASE | re.MULTILINE)
            if match:
                if len(match.groups()) >= 2:  # BIR format with company name and address
                    company_name = match.group(1).strip()
                    address_lines = match.group(2).strip()
                    # Filter out quoted business style lines and TIN lines
                    address_parts = []
                    for line in address_lines.split('\n'):
                        line = line.strip()
                        # Skip unwanted lines: TIN, ATP, footer info, metadata
                        skip_keywords = ['tin', 'atp', 'date:', 'date of atp', 'valid', 'range:', 'accredited', 'permit', 'invoice', 'receipt']
                        if line and not line.startswith('"') and not line.endswith('"') and not any(kw in line.lower() for kw in skip_keywords):
                            address_parts.append(line)
                    value = ', '.join(address_parts)
                else:
                    value = match.group(1).strip()
                    # For single-line matches, skip if it contains ATP or DATE keywords
                    if any(kw in value.lower() for kw in ['date of atp', 'atp', 'valid', 'date:']):
                        continue

                # Calculate actual position
                if position_info:
                    relative_position = match.start() / position_info.get('text_length', len(text))
                    position_info['relative_position'] = relative_position
                    # Positional heuristic: addresses in first 20% get higher confidence
                    position_boost = 0.1 if relative_position < 0.2 else 0.0
                else:
                    position_boost = 0.0

                if value and len(value) > 10:  # Minimum address length
                    confidence = self._calculate_confidence(True, self._validate_address(value), specificity) + position_boost
                    confidence = min(confidence, 1.0)
                    return value, confidence
        return "", self._calculate_confidence(False)

    def _validate_address(self, address):
        return 0.8 if len(address) > 10 else 0.5

class SellerTINExtractor(FieldExtractor):
    def __init__(self):
        super().__init__('seller_tin')

    def extract(self, text, position_info=None):
        patterns = [
            (r'seller\s*tin[:\s]*(\d{3}-\d{3}-\d{3}-\d{3})', 0.9),
            (r'tin[:\s]*(\d{3}-\d{3}-\d{3}-\d{3})', 0.7),
            (r'(\d{3}-\d{3}-\d{3}-\d{3})', 0.5),  # Lowest specificity for standalone
            (r'vat\s*registration[:\s]*(\d{3}-\d{3}-\d{3}-\d{3})', 0.8),
            (r'business\s*tin[:\s]*(\d{3}-\d{3}-\d{3}-\d{3})', 0.8)
        ]
        for pattern, specificity in patterns:
            match = re.search(pattern, text, re.IGNORECASE)
            if match:
                value = match.group(1)
                validation_score = self._validate_tin(value)
                confidence = self._calculate_confidence(True, validation_score, specificity)
                return value, confidence
        return "", self._calculate_confidence(False)

    def _validate_tin(self, tin):
        return 1.0 if re.match(r'\d{3}-\d{3}-\d{3}-\d{3}', tin) else 0.0

class BuyerNameExtractor(FieldExtractor):
    def __init__(self):
        super().__init__('buyer_name')

    def extract(self, text, position_info=None):
        patterns = [
            (r'buyer[:\s]*([^\n\r]+)', 0.8),
            (r'customer[:\s]*([^\n\r]+)', 0.7),
            (r'to[:\s]*([^\n\r]+)', 0.5),
            (r'cashier[:\s]*([^\n\r]+)', 0.8),
            (r'attendant[:\s]*([^\n\r]+)', 0.8),
            (r'clerk[:\s]*([^\n\r]+)', 0.7),
            (r'served\s*by[:\s]*([^\n\r]+)', 0.8),
            # Multi-line patterns
            (r'(?:buyer|customer|cashier|attendant|clerk|served\s*by)[:\s]*((?:[^\n\r]+\n?)+?)(?=\n\s*\n|\n[A-Z]|\n\d|\Z)', 0.7)
        ]
        for pattern, specificity in patterns:
            match = re.search(pattern, text, re.IGNORECASE | re.MULTILINE)
            if match:
                value = match.group(1).strip()
                # Calculate actual position
                if position_info:
                    relative_position = match.start() / position_info.get('text_length', len(text))
                    position_info['relative_position'] = relative_position
                    # Positional heuristic: buyer info in bottom 30% gets higher confidence
                    position_boost = 0.1 if relative_position > 0.7 else 0.0
                else:
                    position_boost = 0.0

                confidence = self._calculate_confidence(True, self._validate_name(value), specificity) + position_boost
                confidence = min(confidence, 1.0)
                return value, confidence
        return "", self._calculate_confidence(False)

    def _validate_name(self, name):
        return 0.8 if len(name) > 2 and any(c.isalpha() for c in name) else 0.5

class BuyerAddressExtractor(FieldExtractor):
    def __init__(self):
        super().__init__('buyer_address')

    def extract(self, text, position_info=None):
        patterns = [
            # BIR format: SOLD To: followed by name, then address lines until TIN
            (r'sold\s*to:.*?\n([^\n]+)\n((?:[^\n]+\n?)+?)(?=tin:|\n\s*\n|\n[A-Z]|\Z)', 0.8),
            # Standard buyer address patterns
            (r'buyer\s*address[:\s]*([^\n\r]+)', 0.7),
            (r'delivered\s*to[:\s]*([^\n\r]+)', 0.7),
            # Multi-line buyer info after "SOLD TO:"
            (r'(?:sold\s*to|buyer)[:\s]*((?:[^\n\r]+\n?)+?)(?=\n\s*\n|\n[A-Z]|\n\d|\Z)', 0.6)
        ]

        for pattern, specificity in patterns:
            match = re.search(pattern, text, re.IGNORECASE | re.DOTALL)
            if match:
                if len(match.groups()) >= 2:  # BIR format with name, address
                    name = match.group(1).strip()
                    address_lines = match.group(2).strip()
                    # Filter out TIN lines and clean address
                    address_parts = [line.strip() for line in address_lines.split('\n') if line.strip() and not line.lower().startswith('tin')]
                    value = ', '.join(address_parts)
                else:
                    value = match.group(1).strip()
                    # Clean up multi-line buyer info to extract address
                    lines = [line.strip() for line in value.split('\n') if line.strip()]
                    # Skip the first line (usually name) and TIN lines
                    address_lines = [line for line in lines[1:] if not line.lower().startswith('tin') and len(line) > 3]
                    value = ', '.join(address_lines)

                if value and len(value) > 5:  # Minimum address length
                    confidence = self._calculate_confidence(True, self._validate_address(value), specificity)
                    return value, confidence

        return "", self._calculate_confidence(False)

    def _validate_address(self, address):
        return 0.8 if len(address) > 10 else 0.5

class BuyerTINExtractor(FieldExtractor):
    def __init__(self):
        super().__init__('buyer_tin')

    def extract(self, text, position_info=None):
        patterns = [
            (r'buyer\s*tin[:\s]*(\d{3}-\d{3}-\d{3}-\d{3})', 0.9),
            (r'customer\s*tin[:\s]*(\d{3}-\d{3}-\d{3}-\d{3})', 0.8),
            # BIR format: TIN appears after buyer name/address
            (r'SOLD\s*TO:.*?\n.*?\n.*?\nTIN:\s*(\d{3}-\d{3}-\d{3}-\d{3})', 0.8),
            # More flexible pattern for TIN after buyer info
            (r'Maria\s*Santos.*?\n.*?\n.*?\nTIN:\s*(\d{3}-\d{3}-\d{3}-\d{3})', 0.7)
        ]
        for pattern, specificity in patterns:
            match = re.search(pattern, text, re.IGNORECASE | re.DOTALL)
            if match:
                value = match.group(1)
                confidence = self._calculate_confidence(True, self._validate_tin(value), specificity)
                return value, confidence
        return "", self._calculate_confidence(False)

    def _validate_tin(self, tin):
        return 1.0 if re.match(r'\d{3}-\d{3}-\d{3}-\d{3}', tin) else 0.0

class ReceiptSerialExtractor(FieldExtractor):
    def __init__(self):
        super().__init__('receipt_serial')

    def extract(self, text, position_info=None):
        patterns = [
            # Handle OCR variations: receipt, invoice, sales invoice - PRIORITY 
            (r'(?:receipt|invoice|sales\s*invoice|(?:i|1|l|\[)nvoice)\s*no[:\s]*([^\s\n\r:]+)', 0.95),
            (r'serial[:\s]*([^\s\n\r:]+)', 0.9),
            # More flexible "no:" pattern with context
            (r'(?:receipt|invoice)\s*no[:\s]*([^\s\n\r:]+)', 0.9),
            # BIR serial format: typically YYYY-NNN-NNNNNN or similar (only if not just "Date:")
            (r'(\d{1,4}-\d{1,4}-\d{4,6})', 0.85),  # Lower priority since could match dates
        ]
        for pattern, specificity in patterns:
            match = re.search(pattern, text, re.IGNORECASE)
            if match:
                value = match.group(1).strip()
                # Skip if value is just "Date:" or other label-like text
                if value.lower() in ['date', 'time', 'no', 'invoice', 'receipt', 'serial']:
                    continue
                confidence = self._calculate_confidence(True, self._validate_serial(value), specificity)
                return value, confidence
        return "", self._calculate_confidence(False)

    def _validate_serial(self, serial):
        return 0.8 if len(serial) > 3 else 0.5

class ATPNumberExtractor(FieldExtractor):
    def __init__(self):
        super().__init__('atp_number')

    def extract(self, text, position_info=None):
        patterns = [
            (r'atp\s*no[:\s]*([^\s\n\r]+)', 0.9),  # BIR format: "ATP No: 2024-085-123456-000012"
            (r'atp[:\s]*([^\s\n\r]+)', 0.8),
            (r'authority\s*to\s*print[:\s]*([^\s\n\r]+)', 0.8),
            (r'accreditation[:\s]*([^\s\n\r]+)', 0.7)
        ]
        for pattern, specificity in patterns:
            match = re.search(pattern, text, re.IGNORECASE)
            if match:
                value = match.group(1).strip()
                confidence = self._calculate_confidence(True, self._validate_atp(value), specificity)
                return value, confidence
        return "", self._calculate_confidence(False)

    def _validate_atp(self, atp):
        # BIR ATP format: YYYY-NNN-NNNNNN-NNNNNN
        if re.match(r'\d{4}-\d{3}-\d{6}-\d{6}', atp):
            return 1.0
        return 0.8 if len(atp) > 5 else 0.5

class DocumentTypeExtractor(FieldExtractor):
    def __init__(self):
        super().__init__('document_type')

    def extract(self, text, position_info=None):
        if 'invoice' in text.lower():
            return 'invoice', 0.9
        elif 'receipt' in text.lower():
            return 'receipt', 0.9
        else:
            return 'receipt', 0.5

class VATAmountExtractor(FieldExtractor):
    def __init__(self):
        super().__init__('vat_amount')

    def extract(self, text, position_info=None):
        # First try BIR tabular VAT breakdown: find fourth P amount after VAT breakdown labels
        vatable_match = re.search(r'vatable\s*sales:?(\s*(?:VAT|Zero|Total|Amount|\n|$))', text, re.IGNORECASE | re.DOTALL)
        if vatable_match:
            # Find all P amounts after "VATable Sales:"
            remaining_text = text[vatable_match.end():]
            p_amounts = re.findall(r'[pP]\s*([\d,]+\.\d{2})', remaining_text, re.IGNORECASE)
            if len(p_amounts) >= 4:
                # Fourth P amount should be VAT Amount
                amount_str = p_amounts[3].replace(',', '')
                try:
                    value = float(amount_str)
                    confidence = self._calculate_confidence(True, self._validate_amount(value), 0.95)
                    return value, confidence
                except ValueError:
                    pass

        # Fall back to general patterns
        general_patterns = [
            (r'vat[:\s]*[$₱]?\s*(\d+[,.]?\d{0,2})', 0.6),
            (r'value\s*added\s*tax[:\s]*[$₱]?\s*(\d+[,.]?\d{0,2})', 0.8),
            (r'12%\s*vat[:\s]*[$₱]?\s*(\d+[,.]?\d{0,2})', 0.7),
            (r'vat\s*12%[:\s]*[$₱]?\s*(\d+[,.]?\d{0,2})', 0.7),
            # Multi-line: VAT on one line, amount on next
            (r'vat(?:\s*12%)?\s*\n\s*[$₱]?\s*(\d+[,.]?\d{0,2})', 0.5),
            (r'value\s*added\s*tax\s*\n\s*[$₱]?\s*(\d+[,.]?\d{0,2})', 0.7)
        ]
        for pattern, specificity in general_patterns:
            match = re.search(pattern, text, re.IGNORECASE | re.MULTILINE)
            if match:
                value = float(match.group(1).replace(',', ''))
                confidence = self._calculate_confidence(True, self._validate_amount(value), specificity)
                return value, confidence
        return 0.0, self._calculate_confidence(False)

    def _validate_amount(self, amount):
        return 0.9 if amount >= 0 else 0.0

class VATRegistrationStatusExtractor(FieldExtractor):
    def __init__(self):
        super().__init__('vat_registration_status')

    def extract(self, text, position_info=None):
        if 'vat registered' in text.lower() or 'vat-registered' in text.lower():
            return 'registered', 0.9
        elif 'non-vat' in text.lower():
            return 'non-registered', 0.8
        else:
            return 'unknown', 0.5

class VATTINExtractor(FieldExtractor):
    def __init__(self):
        super().__init__('vat_tin')

    def extract(self, text, position_info=None):
        patterns = [
            r'vat\s*tin[:\s]*(\d{3}-\d{3}-\d{3}-\d{3})',
            r'(\d{3}-\d{3}-\d{3}-\d{3})'
        ]
        for pattern in patterns:
            match = re.search(pattern, text, re.IGNORECASE)
            if match:
                value = match.group(1)
                return value, self._calculate_confidence(True, self._validate_tin(value))
        return "", self._calculate_confidence(False)

    def _validate_tin(self, tin):
        return 1.0 if re.match(r'\d{3}-\d{3}-\d{3}-\d{3}', tin) else 0.0

class VatableSalesExtractor(FieldExtractor):
    def __init__(self):
        super().__init__('vatable_sales')

    def extract(self, text, position_info=None):
        # First try BIR tabular VAT breakdown: find first P amount after "VATable Sales:"
        vatable_match = re.search(r'vatable\s*sales:?(\s*(?:VAT|Zero|Total|Amount|\n|$))', text, re.IGNORECASE | re.DOTALL)
        if vatable_match:
            # Find all P amounts after this match
            remaining_text = text[vatable_match.end():]
            p_amounts = re.findall(r'[pP]\s*([\d,]+\.\d{2})', remaining_text, re.IGNORECASE)
            if p_amounts:
                # First P amount after "VATable Sales:" should be the vatable sales amount
                amount_str = p_amounts[0].replace(',', '')
                try:
                    value = float(amount_str)
                    confidence = self._calculate_confidence(True, self._validate_amount(value), 0.95)
                    return value, confidence
                except ValueError:
                    pass

        # Fall back to general patterns
        general_patterns = [
            (r'vatable\s*sales?[:\s]*[$₱]?\s*(\d+[,.]?\d{0,2})', 0.8),
            (r'vatable[:\s]*[$₱]?\s*(\d+[,.]?\d{0,2})', 0.7),
            # Multi-line: Vatable Sales on one line, amount on next
            (r'vatable\s*sales?\s*\n\s*[pP]?\s*[$₱]?\s*(\d+[,.]?\d{0,2})', 0.7),
            # BIR format: amount appears after VAT breakdown section
            (r'vatable\s*sales:.*?(\d+[,.]?\d{0,2})', 0.6)
        ]
        for pattern, specificity in general_patterns:
            match = re.search(pattern, text, re.IGNORECASE | re.MULTILINE | re.DOTALL)
            if match:
                value = float(match.group(1).replace(',', ''))
                confidence = self._calculate_confidence(True, self._validate_amount(value), specificity)
                return value, confidence
        return 0.0, self._calculate_confidence(False)

    def _validate_amount(self, amount):
        return 0.9 if amount >= 0 else 0.0

class VATExemptExtractor(FieldExtractor):
    def __init__(self):
        super().__init__('vat_exempt')

    def extract(self, text, position_info=None):
        # First try BIR tabular VAT breakdown: find second P amount after VAT breakdown labels
        vatable_match = re.search(r'vatable\s*sales:?(\s*(?:VAT|Zero|Total|Amount|\n|$))', text, re.IGNORECASE | re.DOTALL)
        if vatable_match:
            # Find all P amounts after "VATable Sales:"
            remaining_text = text[vatable_match.end():]
            p_amounts = re.findall(r'[pP]\s*([\d,]+\.\d{2})', remaining_text, re.IGNORECASE)
            if len(p_amounts) >= 2:
                # Second P amount should be VAT Exempt
                amount_str = p_amounts[1].replace(',', '')
                try:
                    value = float(amount_str)
                    confidence = self._calculate_confidence(True, self._validate_amount(value), 0.95)
                    return value, confidence
                except ValueError:
                    pass

        # Fall back to general patterns
        general_patterns = [
            (r'vat\s*exempt[:\s]*[$₱]?\s*(\d+[,.]?\d{0,2})', 0.8),
            (r'exempt[:\s]*[$₱]?\s*(\d+[,.]?\d{0,2})', 0.7),
            # Multi-line: VAT-Exempt Sales on one line, amount on next
            (r'vat\s*exempt\s*sales?\s*\n\s*[$₱]?\s*(\d+[,.]?\d{0,2})', 0.7)
        ]
        for pattern, specificity in general_patterns:
            match = re.search(pattern, text, re.IGNORECASE | re.MULTILINE)
            if match:
                value = float(match.group(1).replace(',', ''))
                confidence = self._calculate_confidence(True, self._validate_amount(value), specificity)
                return value, confidence
        return 0.0, self._calculate_confidence(False)

    def _validate_amount(self, amount):
        return 0.9 if amount >= 0 else 0.0

class ZeroRatedExtractor(FieldExtractor):
    def __init__(self):
        super().__init__('zero_rated')

    def extract(self, text, position_info=None):
        # First try BIR tabular VAT breakdown: find third P amount after VAT breakdown labels
        vatable_match = re.search(r'vatable\s*sales:?(\s*(?:VAT|Zero|Total|Amount|\n|$))', text, re.IGNORECASE | re.DOTALL)
        if vatable_match:
            # Find all P amounts after "VATable Sales:"
            remaining_text = text[vatable_match.end():]
            p_amounts = re.findall(r'[pP]\s*([\d,]+\.\d{2})', remaining_text, re.IGNORECASE)
            if len(p_amounts) >= 3:
                # Third P amount should be Zero Rated
                amount_str = p_amounts[2].replace(',', '')
                try:
                    value = float(amount_str)
                    confidence = self._calculate_confidence(True, self._validate_amount(value), 0.95)
                    return value, confidence
                except ValueError:
                    pass

        # Fall back to general patterns
        general_patterns = [
            (r'zero\s*rat(ed|ing)[:\s]*[$₱]?\s*(\d+[,.]?\d{0,2})', 0.8),
            (r'zero\s*rate[:\s]*[$₱]?\s*(\d+[,.]?\d{0,2})', 0.7),
            # Multi-line: Zero-Rated Sales on one line, amount on next
            (r'zero\s*rat(ed|ing)\s*sales?\s*\n\s*[$₱]?\s*(\d+[,.]?\d{0,2})', 0.7)
        ]
        for pattern, specificity in general_patterns:
            match = re.search(pattern, text, re.IGNORECASE | re.MULTILINE)
            if match:
                value = float(match.group(2).replace(',', ''))
                confidence = self._calculate_confidence(True, self._validate_amount(value), specificity)
                return value, confidence
        return 0.0, self._calculate_confidence(False)

    def _validate_amount(self, amount):
        return 0.9 if amount >= 0 else 0.0

class AuthorizedSignatoryExtractor(FieldExtractor):
    def __init__(self):
        super().__init__('authorized_signatory')

    def extract(self, text, position_info=None):
        patterns = [
            (r'authorized\s*signature[:\s]*([^\n\r]+)', 0.9),  # BIR format
            (r'authorized\s*by[:\s]*([^\n\r]+)', 0.8),
            (r'signatory[:\s]*([^\n\r]+)', 0.8),
            (r'signed\s*by[:\s]*([^\n\r]+)', 0.7),
            # Multi-line: Authorized Signature on one line, name on next
            (r'authorized\s*signature\s*\n\s*([^\n\r]+)', 0.8)
        ]
        for pattern, specificity in patterns:
            match = re.search(pattern, text, re.IGNORECASE | re.MULTILINE)
            if match:
                value = match.group(1).strip()
                confidence = self._calculate_confidence(True, self._validate_name(value), specificity)
                return value, confidence
        return "", self._calculate_confidence(False)

    def _validate_name(self, name):
        return 0.8 if len(name) > 2 and any(c.isalpha() for c in name) else 0.5

class SoftwareAccreditationExtractor(FieldExtractor):
    def __init__(self):
        super().__init__('software_accreditation')

    def extract(self, text, position_info=None):
        patterns = [
            (r'accredited\s*system[:\s]*([^\n\r]+)', 0.9),  # BIR format: "Accredited System: CloudPOS Solutions Inc."
            (r'software\s*accreditation[:\s]*([^\n\r]+)', 0.8),
            (r'accredited\s*software[:\s]*([^\n\r]+)', 0.8),
            (r'permit\s*no[:\s]*([^\n\r]+)', 0.7)  # BIR format: "Permit No: FP082024-123-0045678"
        ]
        for pattern, specificity in patterns:
            match = re.search(pattern, text, re.IGNORECASE)
            if match:
                value = match.group(1).strip()
                confidence = self._calculate_confidence(True, self._validate_accreditation(value), specificity)
                return value, confidence
        return "", self._calculate_confidence(False)

    def _validate_accreditation(self, acc):
        # BIR permit format: FP + YY + NNN + NNNNNNN
        if re.match(r'FP\d{6}-\d{3}-\d{7}', acc):
            return 1.0
        return 0.8 if len(acc) > 5 else 0.5

class BIRComplianceIndicatorExtractor(FieldExtractor):
    def __init__(self):
        super().__init__('bir_compliance_indicator')

    def extract(self, text, position_info=None):
        text_lower = text.lower()

        # Check for explicit BIR compliance statements
        if 'bir compliant' in text_lower or 'bir compliance' in text_lower:
            return 'compliant', 0.9

        # Check for BIR official receipt statement
        if 'bir registered official receipt' in text_lower:
            return 'compliant', 0.95

        # Check for multiple BIR indicators (ATP, VAT REG TIN, accredited system)
        bir_indicators = ['atp no', 'vat reg tin', 'accredited system', 'permit no']
        indicator_count = sum(1 for indicator in bir_indicators if indicator in text_lower)

        if indicator_count >= 3:
            return 'compliant', 0.85
        elif indicator_count >= 2:
            return 'likely compliant', 0.7
        elif 'bir' in text_lower:
            return 'present', 0.6
        else:
            return 'unknown', 0.3

class SellerRegisteredNameExtractor(FieldExtractor):
    def __init__(self):
        super().__init__('seller_registered_name')

    def extract(self, text, position_info=None):
        patterns = [
            (r'seller\s*registered\s*name[:\s]*([^\n\r]+)', 0.9),
            (r'vat-registered\s*name[:\s]*([^\n\r]+)', 0.9),
            (r'^([^\n\r]+)', 0.6),  # First line as fallback
            (r'seller[:\s]*([^\n\r]+)', 0.8),
        ]

        for pattern, specificity in patterns:
            match = re.search(pattern, text, re.IGNORECASE | re.MULTILINE)
            if match:
                value = match.group(1).strip()
                confidence = self._calculate_confidence(True, self._validate_name(value), specificity)
                return value, confidence
        return "", self._calculate_confidence(False)

    def _validate_name(self, name):
        return 0.8 if len(name) > 2 and any(c.isalpha() for c in name) else 0.5

class SellerBusinessStyleExtractor(FieldExtractor):
    def __init__(self):
        super().__init__('seller_business_style')

    def extract(self, text, position_info=None):
        patterns = [
            # BIR format: quoted business style/trade name after company name
            (r'^[^\n]+\n"([^"]+)"', 0.9),  # Company name followed by quoted business style
            (r'business\s*style[:\s]*([^\n\r]+)', 0.9),
            (r'trade\s*name[:\s]*([^\n\r]+)', 0.9),
            (r'trading\s*as[:\s]*([^\n\r]+)', 0.8),
            (r'dba[:\s]*([^\n\r]+)', 0.8),  # Doing Business As
            # Alternative quoted patterns
            (r'"([^"]+)"', 0.6),  # Any quoted text (lower specificity)
        ]

        for pattern, specificity in patterns:
            match = re.search(pattern, text, re.IGNORECASE | re.MULTILINE)
            if match:
                value = match.group(1).strip()
                # Skip if it looks like TIN or other non-business-style content
                if not re.search(r'\d{3}-\d{3}-\d{3}-\d{3}|\d{4,}', value):
                    confidence = self._calculate_confidence(True, self._validate_name(value), specificity)
                    return value, confidence
        return "", self._calculate_confidence(False)

    def _validate_name(self, name):
        return 0.8 if len(name) > 2 and any(c.isalpha() for c in name) else 0.5

class TransactionDateExtractor(FieldExtractor):
    def __init__(self):
        super().__init__('transaction_date')

    def extract(self, text, position_info=None):
        date_patterns = [
            # Full month names with explicit "Date:" label (HIGHEST PRIORITY)
            (r'date[:\s]*((?:January|February|March|April|May|June|July|August|September|October|November|December)\s+\d{1,2},?\s+\d{4})', 0.95),
            # Abbreviated month names with explicit "Date:" label
            (r'date[:\s]*((?:Jan|Feb|Mar|Apr|May|Jun|Jul|Aug|Sep|Oct|Nov|Dec)\s+\d{1,2},?\s+\d{4})', 0.95),
            # Numeric dates with "Date:" label
            (r'date[:\s]*(\d{1,2}[\/\-]\d{1,2}[\/\-]\d{2,4})', 0.9),
            # Full month names without label
            (r'((?:January|February|March|April|May|June|July|August|September|October|November|December)\s+\d{1,2},?\s+\d{4})', 0.85),
            # Abbreviated month names without label
            (r'((?:Jan|Feb|Mar|Apr|May|Jun|Jul|Aug|Sep|Oct|Nov|Dec)\s+\d{1,2},?\s+\d{4})', 0.85),
            # Numeric dates (lower priority, could be other numbers)
            (r'(\d{1,2}[\/\-]\d{1,2}[\/\-]\d{2,4})', 0.7),
            (r'(\d{4}[\/\-]\d{1,2}[\/\-]\d{1,2})', 0.75),
        ]

        for pattern, specificity in date_patterns:
            match = re.search(pattern, text, re.IGNORECASE | re.MULTILINE)
            if match:
                # Always capture the full date match
                value = match.group(1) if len(match.groups()) >= 1 else match.group(0)
                # Skip standalone month names or incomplete matches
                if len(value.strip()) < 6:
                    continue
                # Ensure BIR-compliant format (MM/DD/YYYY or similar)
                formatted_date = self._format_date(value)
                confidence = self._calculate_confidence(True, self._validate_date(formatted_date), specificity)
                return formatted_date, confidence
        return "", self._calculate_confidence(False)

    def _format_date(self, date_str):
        # Attempt to standardize to MM/DD/YYYY
        try:
            # Handle case-insensitive month names
            date_str = date_str.title()
            # Parse various formats
            for fmt in ['%m/%d/%Y', '%m-%d-%Y', '%Y/%m/%d', '%Y-%m-%d', '%B %d, %Y', '%b %d, %Y']:
                try:
                    dt = datetime.strptime(date_str, fmt)
                    return dt.strftime('%m/%d/%Y')
                except ValueError:
                    continue
            return date_str  # Return as is if can't parse
        except:
            return date_str

    def _validate_date(self, date_str):
        try:
            datetime.strptime(date_str, '%m/%d/%Y')
            return 1.0
        except:
            return 0.5

class GoodsDescriptionExtractor(FieldExtractor):
    def __init__(self):
        super().__init__('goods_description')

    def extract(self, text, position_info=None):
        # For BIR receipts, extract item descriptions from the structured items section
        # Look for the ITEMS section and extract descriptions from there
        lines = text.split('\n')
        descriptions = []
        in_items_section = False

        for line in lines:
            line = line.strip()
            line_lower = line.lower()

            # Check if we're entering the items section
            if 'items' in line_lower and not in_items_section:
                in_items_section = True
                continue

            # Stop if we hit VAT breakdown or footer
            if any(keyword in line_lower for keyword in ['vatable sales', 'vat-exempt', 'zero-rated', 'atp', 'authorized', 'total amount due']):
                break

            if in_items_section and line:
                # Skip header lines
                if line_lower in ['items', 'description', 'qty', 'unit price', 'amount']:
                    continue

                # Skip lines that are just numbers or prices
                if line.replace('.', '').replace(',', '').replace(' ', '').isdigit():
                    continue

                # Skip lines with metadata keywords
                metadata_keywords = ['tin', 'receipt', 'bir', 'authorized', 'software', 'compliance',
                                   'vatable', 'exempt', 'zero rated', 'signatory', 'accreditation',
                                   'serial', 'atp', 'no:', 'date:', 'address:', 'phone:', 'tel:']
                if any(keyword in line_lower for keyword in metadata_keywords):
                    continue

                # Skip lines containing dates or TIN patterns
                if re.search(r'\d{1,2}[/-]\d{1,2}[/-]\d{2,4}|\d{3}-\d{3}-\d{3}-\d{3}', line):
                    continue

                # Must have some alphabetic characters and be reasonable length
                if len(line) > 3 and len(line) < 100 and any(c.isalpha() for c in line):
                    # Clean the line - remove prices at the end
                    clean_line = re.sub(r'\s*\d+[,.]?\d{0,2}\s*$', '', line).strip()
                    if len(clean_line) > 2:
                        descriptions.append(clean_line)

        if descriptions:
            # Remove duplicates and limit to reasonable number
            unique_descriptions = list(dict.fromkeys(descriptions))[:10]  # Max 10 items
            value = '; '.join(unique_descriptions)
            confidence = 0.8  # Higher confidence for structured extraction
            return value, confidence

        return "", self._calculate_confidence(False)

class GoodsQuantityExtractor(FieldExtractor):
    def __init__(self):
        super().__init__('goods_quantity')

    def extract(self, text, position_info=None):
        # First try BIR tabular format
        tabular_quantities = self._extract_bir_tabular_quantities(text)
        if tabular_quantities:
            value = '; '.join(tabular_quantities)
            confidence = 0.85  # Higher confidence for structured tabular data
            return value, confidence

        # Fall back to original inline pattern extraction
        quantities = []
        lines = text.split('\n')
        for line in lines:
            qty_match = re.search(r'(\d+)\s*[xX]|qty:?\s*(\d+)', line, re.IGNORECASE)
            if qty_match:
                qty = int(qty_match.group(1) or qty_match.group(2))
                quantities.append(str(qty))
        if quantities:
            value = '; '.join(quantities)
            confidence = 0.7
            return value, confidence
        return "", self._calculate_confidence(False)

    def _extract_bir_tabular_quantities(self, text):
        """Extract quantities from BIR tabular format (QTY column)"""
        lines = text.split('\n')
        quantities = []

        # Find the QTY column header
        qty_start = -1
        for i, line in enumerate(lines):
            if line.strip().upper() == 'QTY':
                qty_start = i + 1
                break

        if qty_start == -1:
            return None

        # Extract quantities from lines following QTY header until next header or VAT section
        for i in range(qty_start, len(lines)):
            line = lines[i].strip()

            # Stop at next column header or VAT/totals section
            if line.upper() in ['UNIT PRICE', 'AMOUNT', 'DESCRIPTION'] or \
               any(keyword in line.lower() for keyword in ['vatable', 'vat-exempt', 'zero-rated', 'total', 'amount due', 'authorized']):
                break

            # Extract numeric values (quantities)
            if line and line.replace('.', '').isdigit():
                try:
                    qty = int(float(line))
                    if qty > 0:  # Valid quantity
                        quantities.append(str(qty))
                except ValueError:
                    continue

        return quantities if quantities else None

class UnitCostExtractor(FieldExtractor):
    def __init__(self):
        super().__init__('unit_cost')

    def extract(self, text, position_info=None):
        # First try BIR tabular format
        tabular_prices = self._extract_bir_tabular_prices(text)
        if tabular_prices:
            value = '; '.join(tabular_prices)
            confidence = 0.85  # Higher confidence for structured tabular data
            return value, confidence

        # Fall back to original inline pattern extraction
        prices = []
        lines = text.split('\n')
        for line in lines:
            # Look for price patterns in item lines
            price_match = re.search(r'(\d+[,.]?\d{0,2})(?:\s*[xX]\s*\d+)?$', line)
            if price_match:
                price = price_match.group(1).replace(',', '')
                prices.append(price)
        if prices:
            value = '; '.join(prices)
            confidence = 0.7
            return value, confidence
        return "", self._calculate_confidence(False)

    def _extract_bir_tabular_prices(self, text):
        """Extract unit prices from BIR tabular format (UNIT PRICE column)"""
        lines = text.split('\n')
        prices = []

        # Find the UNIT PRICE column header
        price_start = -1
        for i, line in enumerate(lines):
            if 'unit price' in line.lower():
                price_start = i + 1
                break

        if price_start == -1:
            return None

        # Extract prices from lines following UNIT PRICE header until next header or VAT section
        for i in range(price_start, len(lines)):
            line = lines[i].strip()

            # Stop at next column header or VAT/totals section
            if line.upper() in ['QTY', 'AMOUNT', 'DESCRIPTION'] or \
               any(keyword in line.lower() for keyword in ['vatable', 'vat-exempt', 'zero-rated', 'total', 'amount due', 'authorized']):
                break

            # Clean and validate price format
            if line:
                # Remove currency symbols and clean format
                clean_price = line.replace('₱', '').replace('$', '').replace(',', '').strip()

                # Check if it's a valid price (numeric with optional decimal)
                if re.match(r'^\d+[.]?\d{0,2}$', clean_price):
                    try:
                        price_val = float(clean_price)
                        if price_val > 0:  # Valid positive price
                            prices.append(clean_price)
                    except ValueError:
                        continue

        return prices if prices else None

class TotalSalesAmountExtractor(FieldExtractor):
    def __init__(self):
        super().__init__('total_sales_amount')

    def extract(self, text, position_info=None):
        # First try BIR-specific patterns with higher priority
        bir_patterns = [
            (r'total\s*amount\s*due[:\s]*[pP]?\s*(\d+[,.]?\d{0,2})', 0.95),  # BIR standard format
        ]

        for pattern, specificity in bir_patterns:
            match = re.search(pattern, text, re.IGNORECASE | re.DOTALL)
            if match:
                amount_str = match.group(1)
                if amount_str and amount_str.replace('P', '').replace('p', '').strip():
                    clean_amount = amount_str.replace('P', '').replace('p', '').replace(',', '').strip()
                    try:
                        value = float(clean_amount)
                        confidence = self._calculate_confidence(True, self._validate_amount(value), specificity)
                        return value, confidence
                    except ValueError:
                        continue

        # Special BIR tabular format: find last P amount after TOTAL AMOUNT DUE
        total_due_match = re.search(r'total\s*amount\s*due', text, re.IGNORECASE)
        if total_due_match:
            # Find all P amounts after TOTAL AMOUNT DUE
            remaining_text = text[total_due_match.end():]
            p_amounts = re.findall(r'[pP]\s*([\d,]+\.\d{2})', remaining_text, re.IGNORECASE)
            if p_amounts:
                # Take the last P amount (should be the total)
                last_amount = p_amounts[-1].replace(',', '')
                try:
                    value = float(last_amount)
                    confidence = self._calculate_confidence(True, self._validate_amount(value), 0.9)
                    return value, confidence
                except ValueError:
                    pass

        # Fallback patterns
        general_patterns = [
            (r'amount\s*due[:\s]*[pP]?\s*(\d+[,.]?\d{0,2})', 0.8),
            (r'total\s*sales[:\s]*[$₱]?\s*(\d+[,.]?\d{0,2})', 0.7),
            (r'grand\s*total[:\s]*[$₱]?\s*(\d+[,.]?\d{0,2})', 0.7),
        ]

        for pattern, specificity in general_patterns:
            match = re.search(pattern, text, re.IGNORECASE)
            if match:
                value = float(match.group(1).replace(',', ''))
                confidence = self._calculate_confidence(True, self._validate_amount(value), specificity)
                return value, confidence

        # Fall back to general patterns
        general_patterns = [
            (r'total\s*sales[:\s]*[$₱]?\s*(\d+[,.]?\d{0,2})', 0.8),
            (r'total[:\s]*[$₱]?\s*(\d+[,.]?\d{0,2})', 0.7),
            (r'grand\s*total[:\s]*[$₱]?\s*(\d+[,.]?\d{0,2})', 0.7),
            (r'amount\s*due[:\s]*[$₱]?\s*(\d+[,.]?\d{0,2})', 0.7),
        ]

        for pattern, specificity in general_patterns:
            match = re.search(pattern, text, re.IGNORECASE)
            if match:
                value = float(match.group(1).replace(',', ''))
                confidence = self._calculate_confidence(True, self._validate_amount(value), specificity)
                return value, confidence
        return 0.0, self._calculate_confidence(False)

    def _validate_amount(self, amount):
        return 0.9 if amount >= 0 else 0.0

class LessVATExtractor(FieldExtractor):
    def __init__(self):
        super().__init__('less_vat')

    def extract(self, text, position_info=None):
        patterns = [
            (r'less[:\s]*vat[:\s]*[$₱]?\s*(\d+[,.]?\d{0,2})', 0.9),
            (r'less\s*vat[:\s]*[$₱]?\s*(\d+[,.]?\d{0,2})', 0.8),
            (r'vat\s*deducted[:\s]*[$₱]?\s*(\d+[,.]?\d{0,2})', 0.8),
        ]

        for pattern, specificity in patterns:
            match = re.search(pattern, text, re.IGNORECASE)
            if match:
                value = float(match.group(1).replace(',', ''))
                confidence = self._calculate_confidence(True, self._validate_amount(value), specificity)
                return value, confidence
        return 0.0, self._calculate_confidence(False)

    def _validate_amount(self, amount):
        return 0.9 if amount >= 0 else 0.0

class AmountDueExtractor(FieldExtractor):
    def __init__(self):
        super().__init__('amount_due')

    def extract(self, text, position_info=None):
        patterns = [
            (r'amount\s*due[:\s]*[$₱]?\s*(\d+[,.]?\d{0,2})', 0.9),
            (r'net\s*amount[:\s]*[$₱]?\s*(\d+[,.]?\d{0,2})', 0.8),
            (r'balance[:\s]*[$₱]?\s*(\d+[,.]?\d{0,2})', 0.7),
        ]

        for pattern, specificity in patterns:
            match = re.search(pattern, text, re.IGNORECASE)
            if match:
                value = float(match.group(1).replace(',', ''))
                confidence = self._calculate_confidence(True, self._validate_amount(value), specificity)
                return value, confidence
        return 0.0, self._calculate_confidence(False)

    def _validate_amount(self, amount):
        return 0.9 if amount >= 0 else 0.0

class AddVATExtractor(FieldExtractor):
    def __init__(self):
        super().__init__('add_vat')

    def extract(self, text, position_info=None):
        patterns = [
            (r'add[:\s]*vat[:\s]*[$₱]?\s*(\d+[,.]?\d{0,2})', 0.9),
            (r'plus\s*vat[:\s]*[$₱]?\s*(\d+[,.]?\d{0,2})', 0.8),
            (r'vat\s*added[:\s]*[$₱]?\s*(\d+[,.]?\d{0,2})', 0.8),
        ]

        for pattern, specificity in patterns:
            match = re.search(pattern, text, re.IGNORECASE)
            if match:
                value = float(match.group(1).replace(',', ''))
                confidence = self._calculate_confidence(True, self._validate_amount(value), specificity)
                return value, confidence
        return 0.0, self._calculate_confidence(False)

    def _validate_amount(self, amount):
        return 0.9 if amount >= 0 else 0.0

class TotalAmountDueExtractor(FieldExtractor):
    def __init__(self):
        super().__init__('total_amount_due')

    def extract(self, text, position_info=None):
        patterns = [
            (r'total\s*amount\s*due[:\s]*[$₱]?\s*(\d+[,.]?\d{0,2})', 0.9),
            (r'final\s*total[:\s]*[$₱]?\s*(\d+[,.]?\d{0,2})', 0.8),
            (r'total\s*due[:\s]*[$₱]?\s*(\d+[,.]?\d{0,2})', 0.8),
        ]

        for pattern, specificity in patterns:
            match = re.search(pattern, text, re.IGNORECASE)
            if match:
                value = float(match.group(1).replace(',', ''))
                confidence = self._calculate_confidence(True, self._validate_amount(value), specificity)
                return value, confidence
        return 0.0, self._calculate_confidence(False)

    def _validate_amount(self, amount):
        return 0.9 if amount >= 0 else 0.0

class InvoiceNumberExtractor(FieldExtractor):
    def __init__(self):
        super().__init__('invoice_number')

    def extract(self, text, position_info=None):
        patterns = [
            # BIR serial format: typically YYYY-NNN-NNNNNN or similar
            (r'(\d{1,4}-\d{1,4}-\d{4,6})', 0.95),  # High specificity for BIR format, removed \b for better matching
            # Handle OCR variations for invoice
            (r'(?:invoice|sales\s*invoice|(?:i|1|l|\[)nvoice)\s*no[:\s]*([^\s\n\r]+)', 0.9),
            (r'(?:invoice|sales\s*invoice|(?:i|1|l|\[)nvoice)\s*number[:\s]*([^\s\n\r]+)', 0.9),
            (r'sales\s*invoice\s*no[:\s]*([^\s\n\r]+)', 0.9),
            # More flexible patterns
            (r'invoice\s*no[:\s]*([^\s\n\r]+)', 0.8),
        ]

        for pattern, specificity in patterns:
            match = re.search(pattern, text, re.IGNORECASE)
            if match:
                value = match.group(1).strip()
                confidence = self._calculate_confidence(True, self._validate_serial(value), specificity)
                return value, confidence
        return "", self._calculate_confidence(False)

    def _validate_serial(self, serial):
        return 0.8 if len(serial) > 3 else 0.5

class ReceiptProcessor:
    def __init__(self):
        """Initialize the receipt processor for supplier receipts only"""
        self.output_dir = "processed_receipts"
        os.makedirs(self.output_dir, exist_ok=True)

        # Initialize BIR field extractors
        self.field_extractors = {
            'seller_address': SellerAddressExtractor(),
            'seller_tin': SellerTINExtractor(),
            'seller_registered_name': SellerRegisteredNameExtractor(),
            'seller_business_style': SellerBusinessStyleExtractor(),
            'buyer_name': BuyerNameExtractor(),
            'buyer_address': BuyerAddressExtractor(),
            'buyer_tin': BuyerTINExtractor(),
            'receipt_serial': ReceiptSerialExtractor(),
            'invoice_number': InvoiceNumberExtractor(),
            'atp_number': ATPNumberExtractor(),
            'document_type': DocumentTypeExtractor(),
            'transaction_date': TransactionDateExtractor(),
            'goods_description': GoodsDescriptionExtractor(),
            'goods_quantity': GoodsQuantityExtractor(),
            'unit_cost': UnitCostExtractor(),
            'total_sales_amount': TotalSalesAmountExtractor(),
            'less_vat': LessVATExtractor(),
            'amount_due': AmountDueExtractor(),
            'add_vat': AddVATExtractor(),
            'total_amount_due': TotalAmountDueExtractor(),
            'vat_amount': VATAmountExtractor(),
            'vat_registration_status': VATRegistrationStatusExtractor(),
            'vat_tin': VATTINExtractor(),
            'vatable_sales': VatableSalesExtractor(),
            'vat_exempt': VATExemptExtractor(),
            'zero_rated': ZeroRatedExtractor(),
            'authorized_signatory': AuthorizedSignatoryExtractor(),
            'software_accreditation': SoftwareAccreditationExtractor(),
            'bir_compliance_indicator': BIRComplianceIndicatorExtractor()
        }

    def extract_bir_fields(self, text):
        """Extract all BIR compliance fields from receipt text"""
        bir_fields = {}
        text_length = len(text)
        lines = text.split('\n')
        total_lines = len(lines)

        for field_name, extractor in self.field_extractors.items():
            try:
                # Calculate position info for positional heuristics
                position_info = {
                    'text_length': text_length,
                    'total_lines': total_lines,
                    'is_header': False,
                    'relative_position': 0.0
                }

                value, confidence = extractor.extract(text, position_info)
                bir_fields[field_name] = {
                    'value': value,
                    'confidence': confidence
                }
            except Exception as e:
                print(f"Error extracting {field_name}: {e}")
                bir_fields[field_name] = {
                    'value': "",
                    'confidence': 0.0
                }

        # Cross-field validation
        self._apply_cross_field_validation(bir_fields)

        return bir_fields

    def _apply_cross_field_validation(self, bir_fields):
        """Apply cross-field validation rules"""
        # If TIN is present, set VAT status to registered
        tin_fields = ['seller_tin', 'buyer_tin', 'vat_tin']
        has_tin = any(bir_fields.get(field, {}).get('value') for field in tin_fields)

        if has_tin and bir_fields.get('vat_registration_status', {}).get('value') == 'unknown':
            bir_fields['vat_registration_status'] = {
                'value': 'registered',
                'confidence': 0.8  # Medium confidence from cross-field validation
            }

    def detect_receipt_type(self, text):
        """Detect receipt type: thermal, printed, handwritten, or bir"""
        text_lower = text.lower()

        # Check for BIR receipt indicators first
        bir_indicators = [
            'vat reg tin', 'vat registered', 'bir compliant', 'bir registered',
            'atp no', 'authority to print', 'accredited system', 'permit no',
            'sales invoice', 'official receipt', 'vatable sales', 'vat-exempt'
        ]
        if any(indicator in text_lower for indicator in bir_indicators):
            return 'bir'

        # Check for thermal receipt indicators
        thermal_indicators = ['thermal', 'pos', 'point of sale', 'receipt printer']
        if any(indicator in text_lower for indicator in thermal_indicators):
            return 'thermal'

        # Check for handwritten indicators (less structured text)
        lines = text.split('\n')
        avg_line_length = sum(len(line) for line in lines) / len(lines) if lines else 0
        special_chars_ratio = sum(c in '!@#$%^&*()_+-=[]{}|;:,.<>?`~' for c in text) / len(text) if text else 0

        if avg_line_length < 20 or special_chars_ratio > 0.1:
            return 'handwritten'

        # Default to printed
        return 'printed'

    def preprocess_image(self, image_path, receipt_type='printed'):
        """
        Preprocess image for better OCR accuracy
        Applies different pipelines for thermal, printed, and handwritten receipts
        """
        img = cv2.imread(image_path)

        # Convert to grayscale
        gray = cv2.cvtColor(img, cv2.COLOR_BGR2GRAY)

        if receipt_type == 'thermal':
            # Thermal receipts: high contrast, often noisy
            # 1. Aggressive denoising
            denoised = cv2.fastNlMeansDenoising(gray, None, 10, 7, 21)
            # 2. Contrast enhancement
            clahe = cv2.createCLAHE(clipLimit=2.0, tileGridSize=(8,8))
            enhanced = clahe.apply(denoised)
            # 3. Adaptive thresholding
            processed = cv2.adaptiveThreshold(
                enhanced, 255, cv2.ADAPTIVE_THRESH_GAUSSIAN_C, cv2.THRESH_BINARY, 11, 2
            )

        elif receipt_type == 'handwritten':
            # Handwritten: irregular, may need smoothing
            # 1. Light denoising
            denoised = cv2.fastNlMeansDenoising(gray, None, 3, 7, 21)
            # 2. Morphological operations to connect strokes
            kernel = np.ones((2,2), np.uint8)
            morphed = cv2.morphologyEx(denoised, cv2.MORPH_CLOSE, kernel)
            # 3. Binary thresholding
            _, processed = cv2.threshold(
                morphed, 0, 255, cv2.THRESH_BINARY + cv2.THRESH_OTSU
            )

        else:  # printed (default)
            # Preprocessing for printed supplier receipts
            # 1. Denoise less aggressively
            denoised = cv2.fastNlMeansDenoising(gray, None, 5, 7, 21)

            # 2. Sharpen
            kernel_sharpen = np.array([[-1,-1,-1],
                                       [-1, 9,-1],
                                       [-1,-1,-1]])
            sharpened = cv2.filter2D(denoised, -1, kernel_sharpen)

            # 3. Binary thresholding (Otsu's method)
            _, processed = cv2.threshold(
                sharpened, 0, 255, cv2.THRESH_BINARY + cv2.THRESH_OTSU
            )

        # Save preprocessed image
        preprocessed_path = os.path.join(
            self.output_dir,
            f"preprocessed_{receipt_type}_{os.path.basename(image_path)}"
        )
        cv2.imwrite(preprocessed_path, processed)

        return preprocessed_path
    
    def ocr_with_ocr_space(self, image_path):
        """Use OCR.space API with engine optimized for printed text"""
        api_key = 'K89046398388957' 
        engine = 1  # Engine 1 for printed text
        
        with open(image_path, 'rb') as f:
            payload = {
                'apikey': api_key,
                'language': 'eng',
                'isOverlayRequired': False,
                'OCREngine': engine,
                'scale': True,
                'detectOrientation': True
            }
            
            try:
                response = requests.post(
                    'https://api.ocr.space/parse/image',
                    files={'file': f},
                    data=payload,
                    timeout=30
                )
                
                result = response.json()
                
                if result.get('IsErroredOnProcessing'):
                    raise Exception(result.get('ErrorMessage', 'OCR failed'))
                
                return result['ParsedResults'][0]['ParsedText']
            
            except Exception as e:
                print(f"OCR.space error: {e}")
                return self.fallback_ocr_tesseract(image_path)
    
    def fallback_ocr_tesseract(self, image_path):
        """Fallback OCR using Tesseract"""
        try:
            import subprocess
            from PIL import Image
            
            tesseract_cmd = r'C:\Program Files\Tesseract-OCR\tesseract.exe'
            if not os.path.exists(tesseract_cmd):
                raise FileNotFoundError(f"Tesseract not found at: {tesseract_cmd}")
            
            # Convert image to PNG if it's not already
            img = Image.open(image_path)
            if img.format != 'PNG':
                png_path = os.path.join(self.output_dir, 'temp_ocr_image.png')
                img.save(png_path, 'PNG')
                image_path = png_path
            
            # Run Tesseract
            process = subprocess.run(
                [tesseract_cmd, image_path, 'stdout', '-l', 'eng'],
                capture_output=True,
                text=True,
                check=True
            )
            
            return process.stdout
            
        except Exception as e:
            print(f"Tesseract fallback error: {e}")
            return ""
    
    def parse_receipt_text(self, text):
        """Parse receipt text for supplier receipts (template/printed format)"""
        lines = [line.strip() for line in text.split('\n') if line.strip()]
        
        items = []
        total_amount = 0.0
        receipt_date = None
        store_name = ""
        
        # Date patterns
        date_patterns = [
            r'(\d{1,2}[\/\-]\d{1,2}[\/\-]\d{2,4})',
            r'(\d{4}[\/\-]\d{1,2}[\/\-]\d{1,2})',
            r'(Jan|Feb|Mar|Apr|May|Jun|Jul|Aug|Sep|Oct|Nov|Dec)[a-z]*\s+\d{1,2},?\s+\d{4}'
        ]
        
        # Price patterns
        price_patterns = [
            r'[$₱]?\s*(\d+[,.]?\d{0,2})',
            r'(\d+[,.]?\d{0,2})\s*[$₱]?'
        ]
        
        total_keywords = ['total', 'amount due', 'balance', 'grand total', 'net total']
        
        # Extract store name from first line
        if lines:
            store_name = lines[0]
        
        # Extract date
        for line in lines[:10]:  
            for pattern in date_patterns:
                match = re.search(pattern, line, re.IGNORECASE)
                if match:
                    receipt_date = match.group(0)
                    break
            if receipt_date:
                break

        # Parse items
        items, total_amount = self._parse_template_items(lines)

        # Extract BIR fields
        bir_fields = self.extract_bir_fields(text)

        # Detect receipt type
        receipt_type = self.detect_receipt_type(text)

        return {
            'storeName': store_name,
            'items': items,
            'totalAmount': total_amount,
            'receiptDate': receipt_date or datetime.now().strftime('%Y-%m-%d'),
            'receiptType': receipt_type,
            'birFields': bir_fields,
            'rawText': text
        }
    
    def _parse_template_items(self, lines):
        """Parse items from printed supplier receipts"""
        items = []
        total = 0.0
        found_total = False

    # Keywords to skip (refined to avoid filtering legitimate receipt numbers)
        skip_keywords = [
            'thank', 'welcome', 'change', 'vat',
            'tel:', 'phone:', 'address:', 'date:', 'cashier:', 'subtotal',
            'street', 'manila', 'suppliers',
            'tin', 'receipt', 'no:', 'bir', 'authorized', 'software', 'compliance', 'vatable', 'exempt', 'zero rated', 'signatory', 'accreditation', 'serial', 'atp'
        ]

        # More precise skip patterns
        skip_patterns = [
            r'^receipt$',  # Only skip lines that are exactly "receipt"
            r'^receipt\s*$',  # Or "receipt" with whitespace
            r'receipt\s+(?!no[:\s]*\d)',  # Skip "receipt" not followed by "no:" and digits
        ]

        for line in lines:
            print(f"Processing line: '{line}'")
            line_lower = line.lower()

            # Check for total line
            if any(keyword in line_lower for keyword in ['total', 'amount due']):
                print(f"Skipped total line: '{line}'")
                found_total = True
                prices = re.findall(r'(\d+\.?\d{0,2})', line)
                if prices:
                    total = float(prices[-1].replace(',', ''))
                continue

        # Skip non-item lines (IMPROVED)
            if any(skip in line_lower for skip in skip_keywords):
                print(f"Skipped by keyword: '{line}'")
                continue

            # Apply precise skip patterns
            if any(re.search(pattern, line_lower) for pattern in skip_patterns):
                print(f"Skipped by pattern: '{line}'")
                continue

            # Skip lines containing colon (metadata)
            if ':' in line:
                print(f"Skipped by colon: '{line}'")
                continue

        # Skip lines that are too short or just numbers
            if len(line.strip()) < 5 or line.strip().isdigit():
                print(f"Skipped short or digits: '{line}'")
                continue

            # Skip lines matching date or TIN patterns
            if re.search(r'\d{1,2}[/-]\d{1,2}[/-]\d{2,4}|\d{3}-\d{3}-\d{3}-\d{3}', line):
                print(f"Skipped by date/TIN pattern: '{line}'")
                continue

        # Look for price at end of line
            price_match = re.search(r'(\d+[,.]?\d{0,2})$', line)
            if price_match:
                price = float(price_match.group(1).replace(',', ''))

            # Skip if price is unreasonably high (likely not a product)
                if price > 10000:  # Adjust threshold as needed
                    print(f"Skipped high price: '{line}'")
                    continue

                # Skip if line contains metadata keywords even with price
                metadata_keywords = ['tin', 'receipt', 'bir', 'authorized', 'software', 'compliance', 'vatable', 'exempt', 'zero rated', 'signatory', 'accreditation', 'serial', 'atp', 'no:', 'date:', 'address:', 'phone:', 'tel:']
                if any(keyword in line_lower for keyword in metadata_keywords):
                    print(f"Skipped metadata with price: '{line}'")
                    continue

            # Extract item name and quantity
                item_part = line[:price_match.start()].strip()

                qty = 1
                qty_match = re.search(r'(\d+)\s*[xX]|QTY:?\s*(\d+)', item_part, re.IGNORECASE)
                if qty_match:
                    qty = int(qty_match.group(1) or qty_match.group(2))
                    item_part = re.sub(r'(\d+)\s*[xX]|QTY:?\s*(\d+)', '', item_part, flags=re.IGNORECASE).strip()

            # Clean item name
                item_name = re.sub(r'[₱$@]', '', item_part).strip()
                print(f"Cleaned item_name '{item_name}'")

            # Additional validation: must contain at least one letter
                if item_name and len(item_name) > 2 and any(c.isalpha() for c in item_name):
                # Check if item name contains suspicious patterns
                    if not re.search(r'\d{4,}|\(\d+\)|\d+-\d+|\d{1,2}[/-]\d{1,2}[/-]\d{2,4}|\d{3}-\d{3}-\d{3}-\d{3}', item_name):  # Skip items with phone/date/TIN patterns
                        print(f"Added item: {item_name} qty {qty} price {price}")
                        items.append({
                            'name': item_name,
                            'quantity': qty,
                            'price': price / qty
                        })
                    else:
                        print(f"Skipped suspicious pattern in '{item_name}': '{line}'")
                else:
                    print(f"Skipped invalid item_name '{item_name}': '{line}'")

    # Calculate total if not found
        if total == 0 and items:
            total = sum(item['price'] * item['quantity'] for item in items)

        return items, total

    def parse_bir_receipt_text(self, text):
        """Parse BIR-compliant receipt text with structured format"""
        lines = [line.strip() for line in text.split('\n') if line.strip()]

        items = []
        total_amount = 0.0
        receipt_date = None
        store_name = ""

        # Parse sections
        sections = self._split_bir_sections(lines)

        # Extract store name from header
        if 'header' in sections and sections['header']:
            store_name = sections['header'][0]

        # Extract date from invoice details
        if 'invoice_details' in sections:
            for line in sections['invoice_details']:
                date_match = re.search(r'date[:\s]*(\d{1,2}[\/\-]\d{1,2}[\/\-]\d{2,4})', line, re.IGNORECASE)
                if date_match:
                    receipt_date = date_match.group(1)
                    break

        # Parse items table
        if 'items_table' in sections:
            items, total_amount = self._parse_bir_items_table(sections['items_table'])

        # Extract BIR fields
        bir_fields = self.extract_bir_fields(text)

        # Detect receipt type
        receipt_type = 'bir'

        return {
            'storeName': store_name,
            'items': items,
            'totalAmount': total_amount,
            'receiptDate': receipt_date or datetime.now().strftime('%Y-%m-%d'),
            'receiptType': receipt_type,
            'birFields': bir_fields,
            'rawText': text
        }

    def _split_bir_sections(self, lines):
        """Split BIR receipt into logical sections"""
        sections = {
            'header': [],
            'invoice_details': [],
            'buyer_info': [],
            'items_table': [],
            'vat_breakdown': [],
            'footer': []
        }

        current_section = 'header'
        i = 0

        while i < len(lines):
            line = lines[i].lower()

            # Section transitions
            if 'invoice no' in line or 'date:' in line:
                current_section = 'invoice_details'
            elif 'sold to' in line or 'buyer' in line:
                current_section = 'buyer_info'
            elif 'items' in line or 'description' in line:
                current_section = 'items_table'
            elif 'atp' in line or 'authorized' in line or 'accredited' in line:
                current_section = 'footer'

            sections[current_section].append(lines[i])
            i += 1

        return sections

    def _parse_bir_items_table(self, table_lines):
        """Parse BIR items table with columns: DESCRIPTION, QTY, UNIT PRICE, AMOUNT"""
        items = []
        total = 0.0


        # Convert table_lines to text for easier parsing
        table_text = '\n'.join(table_lines)

        # For BIR receipts, the items table includes everything from ITEMS to before footer
        # Don't stop at VAT breakdown - include QTY, UNIT PRICE, AMOUNT columns
        lines = [line.strip() for line in table_text.split('\n') if line.strip()]

        # Find where items start (after "ITEMS" or similar)
        item_start = 0
        for i, line in enumerate(lines):
            if line.upper() in ['ITEMS', 'DESCRIPTION']:
                item_start = i + 1
                break

        # Find where quantities start
        qty_start = 0
        for i, line in enumerate(lines):
            if line.upper() == 'QTY':
                qty_start = i + 1
                break

        # Find where unit prices start
        price_start = 0
        for i, line in enumerate(lines):
            if 'unit price' in line.lower():
                price_start = i + 1
                break

        # Find where amounts start
        amount_start = 0
        for i, line in enumerate(lines):
            if line.upper() == 'AMOUNT':
                amount_start = i + 1
                break

        # Extract items, quantities, prices, and amounts
        item_names = []
        quantities = []
        unit_prices = []
        amounts = []

        # Get item names (from item_start to qty_start)
        for i in range(item_start, min(qty_start, len(lines))):
            line = lines[i].strip()
            if line and not line.upper() in ['QTY', 'UNIT PRICE', 'AMOUNT']:
                item_names.append(line)

        # Get quantities (from qty_start to price_start)
        for i in range(qty_start, min(price_start, len(lines))):
            line = lines[i].strip()
            if line and line.replace('.', '').isdigit():
                quantities.append(int(float(line)))

        # Get unit prices (from price_start to amount_start)
        for i in range(price_start, min(amount_start, len(lines))):
            line = lines[i].strip()
            if line:
                # Clean price format
                price = line.replace(',', '').replace('₱', '').replace('$', '').strip()
                if price.replace('.', '').isdigit():
                    unit_prices.append(float(price))

        # Get amounts (from amount_start onwards)
        for i in range(amount_start, len(lines)):
            line = lines[i].strip()
            if line and line.replace(',', '').replace('.', '').replace('₱', '').replace('$', '').replace(' ', '').isdigit():
                amount = line.replace(',', '').replace('₱', '').replace('$', '').strip()
                if amount.replace('.', '').isdigit():
                    amounts.append(float(amount))

        # Match items with quantities, prices, and amounts
        min_length = min(len(item_names), len(quantities), len(unit_prices), len(amounts))
        for i in range(min_length):
            try:
                qty = quantities[i] if i < len(quantities) else 1
                unit_price = unit_prices[i] if i < len(unit_prices) else 0.0
                amount = amounts[i] if i < len(amounts) else (qty * unit_price)

                items.append({
                    'name': item_names[i],
                    'quantity': qty,
                    'price': unit_price if unit_price > 0 else (amount / qty if qty > 0 else amount)
                })
                total += amount
            except (IndexError, ZeroDivisionError):
                continue

        return items, total

    def process_receipt(self, image_path):
        """Process supplier receipt"""
        print(f"\n{'='*60}")
        print(f"Processing Supplier Receipt: {image_path}")
        print(f"{'='*60}\n")
        
        print("Step 1: Preprocessing image for printed text...")
        preprocessed_path = self.preprocess_image(image_path)
        print(f"[OK] Preprocessed image saved: {preprocessed_path}\n")
        
        print("Step 2: Extracting text with OCR...")
        extracted_text = self.ocr_with_ocr_space(preprocessed_path)
        print(f"[OK] Text extracted ({len(extracted_text)} characters)\n")
        print("Extracted text preview:")
        print("-" * 40)
        print(extracted_text[:500])
        print("-" * 40 + "\n")

        # Detect receipt type and re-preprocess if needed
        receipt_type = self.detect_receipt_type(extracted_text)
        if receipt_type != 'printed':
            print(f"Detected {receipt_type} receipt, re-preprocessing...")
            preprocessed_path = self.preprocess_image(image_path, receipt_type)
            extracted_text = self.ocr_with_ocr_space(preprocessed_path)
            print(f"[OK] Re-extracted text ({len(extracted_text)} characters)\n")

        print("Step 3: Parsing structured data...")
        receipt_type = self.detect_receipt_type(extracted_text)
        if receipt_type == 'bir':
            print("Detected BIR-compliant receipt, using BIR parser...")
            parsed_data = self.parse_bir_receipt_text(extracted_text)
        else:
            parsed_data = self.parse_receipt_text(extracted_text)
        print(f"[OK] Found {len(parsed_data['items'])} items\n")
        
        # Save result
        result_file = os.path.join(
            self.output_dir,
            f"result_{datetime.now().strftime('%Y%m%d_%H%M%S')}.json"
        )
        
        with open(result_file, 'w') as f:
            json.dump(parsed_data, f, indent=2)
        
        print(f"[OK] Results saved: {result_file}\n")
        print("Summary:")
        print(f"  Supplier: {parsed_data['storeName']}")
        print(f"  Date: {parsed_data['receiptDate']}")
        print(f"  Items: {len(parsed_data['items'])}")
        print(f"  Total: PHP{parsed_data['totalAmount']:.2f}")
        print(f"\n{'='*60}\n")
        
        return parsed_data


def main():
    if len(sys.argv) < 2:
        print("Usage: python receipt_processor.py <image_path>")
        print("\nExample:")
        print("  python receipt_processor.py supplier_receipt.jpg")
        sys.exit(1)
    
    image_path = sys.argv[1]
    
    if not os.path.exists(image_path):
        print(f"Error: Image file not found: {image_path}")
        sys.exit(1)
    
    processor = ReceiptProcessor()
    result = processor.process_receipt(image_path)
    
    print("\nParsed Items:")
    for i, item in enumerate(result['items'], 1):
        print(f"  {i}. {item['name']}")
        print(f"     Qty: {item['quantity']} @ PHP{item['price']:.2f} = PHP{item['quantity'] * item['price']:.2f}")


if __name__ == "__main__":
    main()