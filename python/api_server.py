from flask import Flask, request, jsonify
from flask_cors import CORS
import os
import tempfile
from receipt_processor import ReceiptProcessor
from werkzeug.utils import secure_filename
import base64

app = Flask(__name__)
CORS(app)  

UPLOAD_FOLDER = 'uploads'
ALLOWED_EXTENSIONS = {'png', 'jpg', 'jpeg', 'gif', 'bmp'}
MAX_FILE_SIZE = 10 * 1024 * 1024

os.makedirs(UPLOAD_FOLDER, exist_ok=True)

processor = ReceiptProcessor()


def allowed_file(filename):
    return '.' in filename and filename.rsplit('.', 1)[1].lower() in ALLOWED_EXTENSIONS


@app.route('/health', methods=['GET'])
def health_check():
    return jsonify({
        'status': 'ok', 
        'message': 'Supplier receipt processor API is running',
        'supportedTypes': ['template']
    })


@app.route('/api/process-receipt', methods=['POST'])
def process_receipt():
    """
    Process supplier receipt image (printed/template format only)
    
    Request body:
    - file: Receipt image file
    - receiptType: 'template' (other types not supported)
    """
    try:
        receipt_type = request.form.get('receiptType', 'template')
        
        # Only accept template/supplier receipts
        if receipt_type != 'template':
            return jsonify({
                'success': False,
                'error': 'Only supplier receipts (template) are supported. Handwritten receipts are not supported.'
            }), 400
        
        # Handle file upload
        if 'file' not in request.files:
            return jsonify({
                'success': False,
                'error': 'No file provided'
            }), 400
        
        file = request.files['file']
        
        if file.filename == '':
            return jsonify({
                'success': False,
                'error': 'No file selected'
            }), 400
        
        if not allowed_file(file.filename):
            return jsonify({
                'success': False,
                'error': 'Invalid file type. Allowed: PNG, JPG, JPEG, GIF, BMP'
            }), 400
        
        # Check file size
        file.seek(0, os.SEEK_END)
        file_size = file.tell()
        file.seek(0)
        
        if file_size > MAX_FILE_SIZE:
            return jsonify({
                'success': False,
                'error': f'File too large. Max size: {MAX_FILE_SIZE / 1024 / 1024}MB'
            }), 400
        
        # Save uploaded file
        filename = secure_filename(file.filename)
        filepath = os.path.join(UPLOAD_FOLDER, filename)
        file.save(filepath)
        
        # Process receipt
        result = processor.process_receipt(filepath)

        # Extract BIR fields with confidence scores
        bir_fields = result.get('birFields', {})

        # Structure the 22 BIR-compliant fields
        structured_bir_data = {
            'seller_registered_name': bir_fields.get('seller_registered_name', {'value': '', 'confidence': 0.0}),
            'seller_business_style': bir_fields.get('seller_business_style', {'value': '', 'confidence': 0.0}),
            'seller_address': bir_fields.get('seller_address', {'value': '', 'confidence': 0.0}),
            'seller_tin': bir_fields.get('seller_tin', {'value': '', 'confidence': 0.0}),
            'buyer_name': bir_fields.get('buyer_name', {'value': '', 'confidence': 0.0}),
            'buyer_address': bir_fields.get('buyer_address', {'value': '', 'confidence': 0.0}),
            'buyer_tin': bir_fields.get('buyer_tin', {'value': '', 'confidence': 0.0}),
            'transaction_date': bir_fields.get('transaction_date', {'value': '', 'confidence': 0.0}),
            'receipt_serial': bir_fields.get('receipt_serial', {'value': '', 'confidence': 0.0}),
            'atp_number': bir_fields.get('atp_number', {'value': '', 'confidence': 0.0}),
            'document_type': bir_fields.get('document_type', {'value': '', 'confidence': 0.0}),
            'goods_description': bir_fields.get('goods_description', {'value': '', 'confidence': 0.0}),
            'goods_quantity': bir_fields.get('goods_quantity', {'value': '', 'confidence': 0.0}),
            'unit_cost': bir_fields.get('unit_cost', {'value': '', 'confidence': 0.0}),
            'total_sales_amount': bir_fields.get('total_sales_amount', {'value': 0.0, 'confidence': 0.0}),
            'vat_amount': bir_fields.get('vat_amount', {'value': 0.0, 'confidence': 0.0}),
            'vat_registration_status': bir_fields.get('vat_registration_status', {'value': '', 'confidence': 0.0}),
            'vat_tin': bir_fields.get('vat_tin', {'value': '', 'confidence': 0.0}),
            'vat_breakdown': {
                'vatable_sales': bir_fields.get('vatable_sales', {'value': 0.0, 'confidence': 0.0}),
                'vat_exempt': bir_fields.get('vat_exempt', {'value': 0.0, 'confidence': 0.0}),
                'zero_rated': bir_fields.get('zero_rated', {'value': 0.0, 'confidence': 0.0})
            },
            'authorized_signatory': bir_fields.get('authorized_signatory', {'value': '', 'confidence': 0.0}),
            'software_accreditation': bir_fields.get('software_accreditation', {'value': '', 'confidence': 0.0}),
            'bir_compliance_indicator': bir_fields.get('bir_compliance_indicator', {'value': '', 'confidence': 0.0})
        }

        # Structure response data with birFields as separate key
        response_data = {
            'birFields': structured_bir_data,
            'items': result.get('items', []),
            'totalAmount': result.get('totalAmount', 0.0),
            'storeName': result.get('storeName', ''),
            'receiptDate': result.get('receiptDate', ''),
            'rawText': result.get('rawText', '')
        }

        return jsonify({
            'success': True,
            'data': response_data
        })
    
    except Exception as e:
        print(f"Error processing receipt: {e}")
        return jsonify({
            'success': False,
            'error': str(e)
        }), 500


@app.route('/api/process-receipt-base64', methods=['POST'])
def process_receipt_base64():
    """
    Process supplier receipt from base64 encoded image
    
    Request body:
    {
        "image": "base64_encoded_image_data",
        "receiptType": "template" (only template supported)
    }
    """
    try:
        data = request.get_json()
        
        if not data or 'image' not in data:
            return jsonify({
                'success': False,
                'error': 'No image data provided'
            }), 400
        
        receipt_type = data.get('receiptType', 'template')
        
        # Only accept template/supplier receipts
        if receipt_type != 'template':
            return jsonify({
                'success': False,
                'error': 'Only supplier receipts (template) are supported'
            }), 400
        
        # Decode base64 image
        image_data = data['image']
        
        # Remove data URL prefix if present
        if 'base64,' in image_data:
            image_data = image_data.split('base64,')[1]
        
        # Decode and save to temp file
        image_bytes = base64.b64decode(image_data)
        
        with tempfile.NamedTemporaryFile(delete=False, suffix='.jpg') as temp_file:
            temp_file.write(image_bytes)
            temp_path = temp_file.name
        
        # Process receipt
        result = processor.process_receipt(temp_path)

        # Clean up temp file
        os.remove(temp_path)

        # Extract BIR fields with confidence scores
        bir_fields = result.get('birFields', {})

        # Structure the 22 BIR-compliant fields
        structured_bir_data = {
            'seller_registered_name': bir_fields.get('seller_registered_name', {'value': '', 'confidence': 0.0}),
            'seller_business_style': bir_fields.get('seller_business_style', {'value': '', 'confidence': 0.0}),
            'seller_address': bir_fields.get('seller_address', {'value': '', 'confidence': 0.0}),
            'seller_tin': bir_fields.get('seller_tin', {'value': '', 'confidence': 0.0}),
            'buyer_name': bir_fields.get('buyer_name', {'value': '', 'confidence': 0.0}),
            'buyer_address': bir_fields.get('buyer_address', {'value': '', 'confidence': 0.0}),
            'buyer_tin': bir_fields.get('buyer_tin', {'value': '', 'confidence': 0.0}),
            'transaction_date': bir_fields.get('transaction_date', {'value': '', 'confidence': 0.0}),
            'receipt_serial': bir_fields.get('receipt_serial', {'value': '', 'confidence': 0.0}),
            'atp_number': bir_fields.get('atp_number', {'value': '', 'confidence': 0.0}),
            'document_type': bir_fields.get('document_type', {'value': '', 'confidence': 0.0}),
            'goods_description': bir_fields.get('goods_description', {'value': '', 'confidence': 0.0}),
            'goods_quantity': bir_fields.get('goods_quantity', {'value': '', 'confidence': 0.0}),
            'unit_cost': bir_fields.get('unit_cost', {'value': '', 'confidence': 0.0}),
            'total_sales_amount': bir_fields.get('total_sales_amount', {'value': 0.0, 'confidence': 0.0}),
            'vat_amount': bir_fields.get('vat_amount', {'value': 0.0, 'confidence': 0.0}),
            'vat_registration_status': bir_fields.get('vat_registration_status', {'value': '', 'confidence': 0.0}),
            'vat_tin': bir_fields.get('vat_tin', {'value': '', 'confidence': 0.0}),
            'vat_breakdown': {
                'vatable_sales': bir_fields.get('vatable_sales', {'value': 0.0, 'confidence': 0.0}),
                'vat_exempt': bir_fields.get('vat_exempt', {'value': 0.0, 'confidence': 0.0}),
                'zero_rated': bir_fields.get('zero_rated', {'value': 0.0, 'confidence': 0.0})
            },
            'authorized_signatory': bir_fields.get('authorized_signatory', {'value': '', 'confidence': 0.0}),
            'software_accreditation': bir_fields.get('software_accreditation', {'value': '', 'confidence': 0.0}),
            'bir_compliance_indicator': bir_fields.get('bir_compliance_indicator', {'value': '', 'confidence': 0.0})
        }

        # Structure response data with birFields as separate key
        response_data = {
            'birFields': structured_bir_data,
            'items': result.get('items', []),
            'totalAmount': result.get('totalAmount', 0.0),
            'storeName': result.get('storeName', ''),
            'receiptDate': result.get('receiptDate', ''),
            'rawText': result.get('rawText', '')
        }

        return jsonify({
            'success': True,
            'data': response_data
        })
    
    except Exception as e:
        print(f"Error processing receipt: {e}")
        return jsonify({
            'success': False,
            'error': str(e)
        }), 500


@app.errorhandler(413)
def request_entity_too_large(error):
    return jsonify({
        'success': False,
        'error': 'File too large'
    }), 413


@app.errorhandler(500)
def internal_error(error):
    return jsonify({
        'success': False,
        'error': 'Internal server error'
    }), 500


if __name__ == '__main__':
    print("\n" + "="*60)
    print("Supplier Receipt Processing API Server")
    print("="*60)
    print(f"Upload folder: {os.path.abspath(UPLOAD_FOLDER)}")
    print(f"Max file size: {MAX_FILE_SIZE / 1024 / 1024}MB")
    print(f"Allowed extensions: {', '.join(ALLOWED_EXTENSIONS)}")
    print(f"Supported receipt types: template (printed supplier receipts)")
    print("\nEndpoints:")
    print("  GET  /health - Health check")
    print("  POST /api/process-receipt - Process receipt (file upload)")
    print("  POST /api/process-receipt-base64 - Process receipt (base64)")
    print("\nNote: Only printed supplier receipts are supported.")
    print("      Handwritten receipt processing has been removed.")
    print("\nStarting server on http://localhost:5000")
    print("="*60 + "\n")
    
    app.run(debug=True, host='0.0.0.0', port=5000)