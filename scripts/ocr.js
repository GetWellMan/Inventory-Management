console.log('ocr.js loading...');

document.addEventListener('DOMContentLoaded', async () => {
    console.log('ocr.js DOMContentLoaded');
    const session = await window.authHelpers.requireAuth();
    if (!session) return;

    // Add close button handler for processed receipt display
    const closeBtn = document.getElementById('close-processed-display');
    if (closeBtn) {
        closeBtn.addEventListener('click', () => {
            document.getElementById('processed-receipt-display').style.display = 'none';
        });
    }

    // Add cancel button handler
    const cancelBtn = document.getElementById('cancel-processed-display');
    if (cancelBtn) {
        cancelBtn.addEventListener('click', () => {
            document.getElementById('processed-receipt-display').style.display = 'none';
        });
    }

    // Add confirm button handler
    const confirmBtn = document.getElementById('confirm-inventory-update');
    if (confirmBtn) {
        confirmBtn.addEventListener('click', async () => {
            await confirmAndUpdateInventoryFromDisplay();
        });
    }

    await loadProcessingHistory();
});

// Configuration for Python backend
const PYTHON_API_URL = 'https://inventory-management-ci3m.onrender.com'; // Updated to deployed backend

// Export to window immediately
window.showReceiptTypeDialog = function() {
    console.log('showReceiptTypeDialog called');
    const dialog = document.createElement('div');
    dialog.className = 'modal active';
    dialog.style.cssText = `
        position: fixed;
        top: 0;
        left: 0;
        right: 0;
        bottom: 0;
        background: rgba(0, 0, 0, 0.5);
        display: flex;
        align-items: center;
        justify-content: center;
        z-index: 10000;
    `;
    dialog.innerHTML = `
        <div style="background: white; border-radius: 8px; box-shadow: 0 4px 6px rgba(0,0,0,0.1); max-width: 400px; width: 90%;">
            <div style="padding: 20px; border-bottom: 1px solid #e5e7eb;">
                <h2 style="margin: 0; font-size: 18px; font-weight: 600;">Select Receipt Type</h2>
                <button onclick="this.closest('.modal').remove()" style="position: absolute; top: 20px; right: 20px; background: none; border: none; font-size: 20px; cursor: pointer; color: #666;">
                    <i class="fas fa-times"></i>
                </button>
            </div>
            <div style="padding: 24px;">
                <p style="margin-bottom: 20px; color: #666;">
                    Is this receipt from a supplier (stock in) or a customer (stock out)?
                </p>
                <div style="display: grid; gap: 12px;">
                    <button onclick="window.processReceipt('inbound')" style="padding: 12px 20px; background: #3b82f6; color: white; border: none; border-radius: 6px; cursor: pointer; font-size: 14px; font-weight: 500; display: flex; align-items: center; justify-content: center; gap: 8px;">
                        <i class="fas fa-arrow-down"></i>
                        Supplier Receipt (Stock In)
                    </button>
                </div>
            </div>
        </div>
    `;
    document.body.appendChild(dialog);
    console.log('Dialog added to body');
}

window.processReceipt = async function(receiptType) {
    document.querySelector('.modal')?.remove();
    
    const selectedFile = window.selectedReceiptFile;
    if (!selectedFile) return;

    const processBtn = document.getElementById('process-receipt-btn');
    const originalText = processBtn.innerHTML;
    processBtn.innerHTML = '<i class="fas fa-spinner fa-spin"></i> Processing...';
    processBtn.disabled = true;

    try {
        console.log('Starting OCR processing...');
        const progressDialog = showProgressDialog();
        
        // Check if Python backend is available
        const backendAvailable = await checkBackendHealth();
        
        let extractedData;
        
        if (backendAvailable) {
            console.log('Using Python backend for OCR...');
            extractedData = await processWithPythonBackend(selectedFile, progressDialog);
        } else {
            console.log('Python backend unavailable, using Tesseract.js fallback...');
            window.utils.showToast('Python backend not available, using browser OCR (less accurate)', 'warning');
            extractedData = await processWithTesseract(selectedFile, progressDialog);
        }
        
        progressDialog.remove();
        
        console.log('Extracted data:', extractedData);

        if (!extractedData || extractedData.items.length === 0) {
            throw new Error('No items detected. Please ensure the image is clear and try again.');
        }

        // Check for BIR compliance issues
        const birValidation = extractedData.birValidation;
        if (birValidation) {
            if (birValidation.status === 'non_compliant') {
                // Show warning for non-compliant receipts
                const proceed = confirm(
                    '⚠️ WARNING: This receipt appears to be BIR NON-COMPLIANT!\n\n' +
                    'Non-compliant receipts may not be valid for tax purposes and could cause issues with BIR audits.\n\n' +
                    'Do you want to proceed with processing this receipt anyway?\n\n' +
                    'Click "OK" to continue or "Cancel" to stop processing.'
                );

                if (!proceed) {
                    // Reset UI and stop processing
                    processBtn.innerHTML = originalText;
                    processBtn.disabled = false;
                    window.selectedReceiptFile = null;
                    document.getElementById('selected-file-info').style.display = 'none';
                    document.getElementById('receipt-file-input').value = '';
                    window.utils.showToast('Receipt processing cancelled due to non-compliance.', 'warning');
                    return;
                }

                window.utils.showToast('⚠️ Processing non-compliant receipt - use with caution!', 'warning');
            } else if (birValidation.lowConfidenceFields.length > 0) {
                const lowConfidenceCount = birValidation.lowConfidenceFields.length;
                window.utils.showToast(`Warning: ${lowConfidenceCount} BIR field(s) have low confidence. Please review carefully.`, 'warning');
            }
        }

        // Upload image to Supabase storage
        const imageUrl = await uploadReceiptImage(selectedFile);

        // Save to database
        const receiptId = await saveReceiptToDatabase(selectedFile.name, imageUrl, extractedData, receiptType);

        // Display processed receipt with BIR fields
        displayProcessedReceipt(extractedData, receiptType, receiptId);

        // Reset file input
        window.selectedReceiptFile = null;
        document.getElementById('selected-file-info').style.display = 'none';
        document.getElementById('receipt-file-input').value = '';

        // Show success message
        window.utils.showToast(`Successfully processed receipt! ${extractedData.items.length} items detected.`, 'success');
        
    } catch (error) {
        console.error('Error processing receipt:', error);

        // Handle specific BIR non-compliance error
        if (error.message.includes('BIR_NON_COMPLIANT')) {
            window.utils.showToast('❌ This receipt is not BIR-compliant and cannot be processed. Please use a valid BIR-compliant receipt.', 'error');
        } else {
            alert('Error processing receipt: ' + error.message);
        }
    } finally {
        processBtn.innerHTML = originalText;
        processBtn.disabled = false;
    }
};

// Check if Python backend is running
async function checkBackendHealth() {
    try {
        const response = await fetch(`${PYTHON_API_URL}/health`, {
            method: 'GET',
            signal: AbortSignal.timeout(3000) // 3 second timeout
        });
        return response.ok;
    } catch (error) {
        console.warn('Python backend health check failed:', error);
        return false;
    }
}

// Process with Python backend (more accurate for printed receipts)
async function processWithPythonBackend(file, progressDialog) {
    updateProgress(progressDialog, 20, 'Uploading to processing server...');

    const formData = new FormData();
    formData.append('file', file);
    formData.append('receiptType', 'template');

    const response = await fetch(`${PYTHON_API_URL}/api/process-receipt`, {
        method: 'POST',
        body: formData
    });

    if (!response.ok) {
        const error = await response.json();
        throw new Error(error.error || 'Processing failed');
    }

    updateProgress(progressDialog, 60, 'Extracting text...');

    const result = await response.json();

    updateProgress(progressDialog, 90, 'Parsing items...');

    if (!result.success) {
        throw new Error(result.error || 'Processing failed');
    }

    // Process BIR fields for enhanced validation
    const processedData = result.data;

    // Always perform BIR validation if we have any data
    processedData.birValidation = processedData.birFields ?
        calculateBIRValidation(processedData.birFields) :
        { status: 'non_compliant', confidence: 0.0, lowConfidenceFields: [] };

    // Early rejection of non-compliant receipts to prevent freezing
    if (processedData.birValidation.status === 'non_compliant') {
        throw new Error('BIR_NON_COMPLIANT: This receipt does not meet BIR compliance requirements and cannot be processed. Please use a valid BIR-compliant receipt.');
    }

    return processedData;
}

// Calculate BIR validation status from extracted fields
function calculateBIRValidation(birFields) {
    if (!birFields) return { status: 'unknown', confidence: 0.5, lowConfidenceFields: [] };

    const criticalFields = ['seller_tin', 'vat_amount', 'vat_registration_status'];
    const importantFields = ['seller_address', 'buyer_name', 'receipt_serial', 'document_type'];

    const validFields = [];
    const lowConfidenceFields = [];
    let criticalFieldCount = 0;
    let criticalFieldFailures = 0;
    let hasComplianceIndicator = false;
    let complianceIndicatorValue = '';
    let complianceIndicatorConfidence = 0;

    // Check for explicit compliance indicator first
    if (birFields.bir_compliance_indicator && birFields.bir_compliance_indicator.value) {
        hasComplianceIndicator = true;
        complianceIndicatorValue = birFields.bir_compliance_indicator.value.toString().toLowerCase();
        complianceIndicatorConfidence = birFields.bir_compliance_indicator.confidence || 0;
    }

    // Filter and validate fields
    for (const [fieldName, fieldData] of Object.entries(birFields)) {
        if (fieldData && typeof fieldData.confidence === 'number' && fieldData.value) {
            const isCritical = criticalFields.includes(fieldName);

            // Track critical field status
            if (isCritical) {
                criticalFieldCount++;
                if (fieldData.confidence < 0.6) {
                    criticalFieldFailures++;
                }
            }

            // Only include fields with reasonable confidence (>= 0.4)
            if (fieldData.confidence >= 0.4) {
                const weight = isCritical ? 2 : importantFields.includes(fieldName) ? 1.5 : 1;
                validFields.push({
                    name: fieldName,
                    confidence: fieldData.confidence,
                    weight: weight,
                    isCritical: isCritical
                });
            }

            // Track low confidence fields (< 0.7) for warnings
            if (fieldData.confidence < 0.7) {
                lowConfidenceFields.push({
                    field: fieldName,
                    value: fieldData.value,
                    confidence: fieldData.confidence
                });
            }
        }
    }

    // Check explicit compliance indicator first
    if (hasComplianceIndicator) {
        if (complianceIndicatorValue.includes('non') || complianceIndicatorValue.includes('not') ||
            complianceIndicatorValue === 'false' || complianceIndicatorValue === '0') {
            return {
                status: 'non_compliant',
                confidence: Math.max(0.1, validFields.length > 0 ? validFields.reduce((sum, f) => sum + f.confidence, 0) / validFields.length : 0.2),
                lowConfidenceFields
            };
        }
        if (complianceIndicatorValue === 'compliant' || complianceIndicatorValue === 'true' ||
            complianceIndicatorValue === '1' || complianceIndicatorValue.includes('yes')) {
            // Even if indicator says compliant, check if we have the required fields
            if (criticalFieldCount === 0 || criticalFieldFailures > criticalFieldCount / 2) {
                return {
                    status: 'partial',
                    confidence: Math.min(0.75, Math.max(0.6, validFields.length > 0 ? validFields.reduce((sum, f) => sum + f.confidence, 0) / validFields.length : 0.6)),
                    lowConfidenceFields
                };
            }
            
            // Receipt is marked as compliant with explicit indicator
            // Boost confidence based on indicator confidence and critical fields
            let baseConfidence = complianceIndicatorConfidence;
            
            // Calculate average confidence of critical fields
            const criticalFieldsData = Object.entries(birFields)
                .filter(([name]) => criticalFields.includes(name))
                .map(([, data]) => data?.confidence || 0)
                .filter(c => c > 0);
            
            const avgCriticalConfidence = criticalFieldsData.length > 0 
                ? criticalFieldsData.reduce((sum, c) => sum + c, 0) / criticalFieldsData.length 
                : 0.7;
            
            // Calculate final confidence: weighted average of indicator and critical fields
            const finalConfidence = (baseConfidence * 0.6 + avgCriticalConfidence * 0.4);
            const boostedConfidence = Math.min(0.99, Math.max(0.9, finalConfidence));
            
            return {
                status: 'compliant',
                confidence: boostedConfidence,
                lowConfidenceFields
            };
        }
    }

    // If no critical fields detected or too many critical failures, mark as non-compliant
    if (criticalFieldCount === 0 || criticalFieldFailures > criticalFieldCount / 2) {
        return {
            status: 'non_compliant',
            confidence: Math.min(0.4, validFields.length > 0 ? validFields.reduce((sum, f) => sum + f.confidence, 0) / validFields.length : 0.2),
            lowConfidenceFields
        };
    }

    // Calculate percentile-based confidence (75th percentile of valid fields)
    if (validFields.length === 0) {
        return { status: 'non_compliant', confidence: 0.1, lowConfidenceFields: [] };
    }

    // Sort by confidence for percentile calculation
    validFields.sort((a, b) => a.confidence - b.confidence);

    // Calculate 75th percentile (more robust than mean)
    const percentileIndex = Math.floor(validFields.length * 0.75);
    const percentile75Confidence = validFields[percentileIndex]?.confidence || validFields[0].confidence;

    // Apply critical field penalty if any critical field has low confidence
    const criticalPenalty = criticalFieldFailures > 0 ? 0.1 * criticalFieldFailures : 0;
    const adjustedConfidence = Math.max(0.1, percentile75Confidence - criticalPenalty);

    // Determine validation status with adjusted thresholds
    let status = 'unknown';
    if (adjustedConfidence >= 0.75) {
        status = 'compliant';
    } else if (adjustedConfidence >= 0.6) {
        status = 'partial';
    } else if (adjustedConfidence >= 0.4) {
        status = 'needs_review';
    } else {
        status = 'non_compliant';
    }

    return {
        status,
        confidence: adjustedConfidence,
        lowConfidenceFields
    };
}

// Fallback: Process with Tesseract.js (less accurate)
async function processWithTesseract(file, progressDialog) {
    const imageDataUrl = await fileToDataURL(file);
    
    updateProgress(progressDialog, 30, 'Loading OCR engine...');
    
    const result = await Tesseract.recognize(
        imageDataUrl,
        'eng',
        {
            logger: m => {
                if (m.status === 'recognizing text') {
                    const progress = 30 + Math.round(m.progress * 50);
                    updateProgress(progressDialog, progress, 'Extracting text...');
                }
            }
        }
    );
    
    updateProgress(progressDialog, 90, 'Parsing items...');
    
    const extractedText = result.data.text;
    console.log('Extracted text:', extractedText);
    
    return parseReceiptText(extractedText);
}

function showProgressDialog() {
    const dialog = document.createElement('div');
    dialog.className = 'modal active';
    dialog.innerHTML = `
        <div class="modal-content" style="max-width: 400px;">
            <div style="padding: 40px; text-align: center;">
                <i class="fas fa-scanner" style="font-size: 48px; color: var(--primary-color); margin-bottom: 20px;"></i>
                <h3 style="font-size: 18px; font-weight: 600; margin-bottom: 12px;">Processing Receipt</h3>
                <p id="progress-message" style="color: var(--text-secondary); margin-bottom: 20px;">Initializing...</p>
                <div style="width: 100%; height: 8px; background: var(--bg-light); border-radius: 4px; overflow: hidden;">
                    <div id="progress-bar" style="height: 100%; background: var(--primary-color); width: 0%; transition: width 0.3s;"></div>
                </div>
                <p id="progress-text" style="margin-top: 12px; font-size: 14px; color: var(--text-secondary);">0%</p>
            </div>
        </div>
    `;
    document.body.appendChild(dialog);
    return dialog;
}

function updateProgress(dialog, percent, message = null) {
    const progressBar = dialog.querySelector('#progress-bar');
    const progressText = dialog.querySelector('#progress-text');
    const progressMessage = dialog.querySelector('#progress-message');
    
    if (progressBar) progressBar.style.width = `${percent}%`;
    if (progressText) progressText.textContent = `${percent}%`;
    if (message && progressMessage) progressMessage.textContent = message;
}

function fileToDataURL(file) {
    return new Promise((resolve, reject) => {
        const reader = new FileReader();
        reader.onload = (e) => resolve(e.target.result);
        reader.onerror = reject;
        reader.readAsDataURL(file);
    });
}

function parseReceiptText(text) {
    const lines = text.split('\n').filter(line => line.trim());
    let items = [];
    let totalAmount = 0;
    let receiptDate = null;
    let storeName = '';

    const pricePattern = /₱?\s*(\d+\.\d{2}|\d{2,}\.\d{1,2}|\d{3,})/g;
    const datePattern = /(\d{1,2}[\/\-]\d{1,2}[\/\-]\d{2,4})|(\d{4}[\/\-]\d{1,2}[\/\-]\d{1,2})/;
    const totalPattern = /total|amount|subtotal/i;

    if (lines.length > 0) {
        storeName = lines[0].trim();
    }

    for (const line of lines) {
        const dateMatch = line.match(datePattern);
        if (dateMatch) {
            receiptDate = dateMatch[0];
            break;
        }
    }

    // First pass: Try standard parsing (items and prices on same line)
    let foundTotal = false;
    for (let i = 0; i < lines.length; i++) {
        const line = lines[i].trim();
        if (!line) continue;

        if (totalPattern.test(line)) {
            foundTotal = true;
            const prices = line.match(pricePattern);
            if (prices && prices.length > 0) {
                const lastPrice = prices[prices.length - 1].replace(/[₱\s,]/g, '');
                totalAmount = parseFloat(lastPrice);
            }
            continue;
        }

        if (line.toLowerCase().includes('receipt') ||
            line.toLowerCase().includes('thank you') ||
            line.toLowerCase().includes('cashier') ||
            line.toLowerCase().includes('tel:') ||
            line.toLowerCase().includes('date:') ||
            line.includes(':') ||
            line.length < 3) {
            continue;
        }

        const prices = [...line.matchAll(pricePattern)];
        if (prices.length > 0) {
            const lastPriceMatch = prices[prices.length - 1];
            const price = parseFloat(lastPriceMatch[1].replace(/,/g, ''));

            let itemName = line.substring(0, lastPriceMatch.index).trim();
            let quantity = 1;

            const qtyMatch = itemName.match(/(\d+)\s*[xX]|QTY:?\s*(\d+)/i);
            if (qtyMatch) {
                quantity = parseInt(qtyMatch[1] || qtyMatch[2]);
                itemName = itemName.replace(/(\d+)\s*[xX]|QTY:?\s*(\d+)/i, '').trim();
            }

            if (itemName && price > 0 && itemName.length > 2) {
                items.push({
                    name: itemName,
                    quantity: quantity,
                    price: price / quantity
                });
            }
        }
    }

    // If no items found with standard parsing, try tabular format parsing
    if (items.length === 0) {
        console.log('[PARSER] No items found with standard parsing, trying tabular format...');
        items = parseTabularReceipt(lines, pricePattern, totalPattern);

        // Extract total from tabular parsing if not found
        if (totalAmount === 0) {
            for (const line of lines) {
                if (totalPattern.test(line)) {
                    const prices = line.match(pricePattern);
                    if (prices && prices.length > 0) {
                        const lastPrice = prices[prices.length - 1].replace(/[₱\s,]/g, '');
                        totalAmount = parseFloat(lastPrice);
                        break;
                    }
                }
            }
        }
    }

    if (totalAmount === 0 && items.length > 0) {
        totalAmount = items.reduce((sum, item) => sum + (item.price * item.quantity), 0);
    }

    return {
        storeName,
        items,
        totalAmount,
        receiptDate: receiptDate || new Date().toISOString().split('T')[0],
        rawText: text
    };
}

// Parse tabular format receipts where items and prices are in separate columns
function parseTabularReceipt(lines, pricePattern, totalPattern) {
    const items = [];
    let itemSection = [];
    let priceSection = [];
    let foundItemHeader = false;
    let foundPriceHeader = false;

    console.log('[TABULAR PARSER] Analyzing receipt structure...');

    for (let i = 0; i < lines.length; i++) {
        const line = lines[i].trim();
        if (!line) continue;

        // Look for "ITEM" header to start item collection
        if (line.toUpperCase() === 'ITEM' && !foundItemHeader) {
            foundItemHeader = true;
            console.log('[TABULAR PARSER] Found ITEM header, starting item collection');
            continue;
        }

        // Look for "QTY PRICE" header to start price collection
        if (line.toLowerCase().includes('qty') && line.toLowerCase().includes('price') && !foundPriceHeader) {
            foundPriceHeader = true;
            foundItemHeader = false; // Stop collecting items
            console.log('[TABULAR PARSER] Found QTY PRICE header, starting price collection');
            continue;
        }

        // Stop if we hit totals or other footer content
        if (totalPattern.test(line) || line.toLowerCase().includes('subtotal') ||
            line.toLowerCase().includes('vat') || line.toLowerCase().includes('total')) {
            console.log('[TABULAR PARSER] Hit footer section, stopping collection');
            break;
        }

        // Skip header/footer lines
        if (line.toLowerCase().includes('receipt') ||
            line.toLowerCase().includes('thank you') ||
            line.toLowerCase().includes('cashier') ||
            line.toLowerCase().includes('tel:') ||
            line.toLowerCase().includes('date:') ||
            line.includes(':') ||
            line.length < 3) {
            continue;
        }

        // Collect items after ITEM header
        if (foundItemHeader && !foundPriceHeader) {
            // Must look like a product name - contain letters and be reasonable length
            const cleanLine = line.replace(/[^\w\s]/g, '').trim();
            if (cleanLine.length >= 3 && cleanLine.length <= 50 && /[a-zA-Z]/.test(cleanLine)) {
                // Additional check: should not be mostly numbers
                const wordCount = cleanLine.split(/\s+/).length;
                const numberCount = (cleanLine.match(/\d+/g) || []).length;
                if (numberCount < wordCount) { // More words than numbers
                    itemSection.push(line.trim());
                    console.log(`[TABULAR PARSER] Added item: "${line.trim()}"`);
                }
            }
        }

        // Collect prices after QTY PRICE header
        if (foundPriceHeader) {
            const prices = line.match(pricePattern);
            if (prices) {
                // Extract all prices from this line
                const linePrices = [];
                for (const match of line.matchAll(pricePattern)) {
                    const price = parseFloat(match[1].replace(/,/g, ''));
                    if (price > 0 && price < 10000) { // Reasonable price range
                        linePrices.push(price);
                    }
                }
                if (linePrices.length > 0) {
                    priceSection.push(...linePrices);
                    console.log(`[TABULAR PARSER] Added prices: [${linePrices.join(', ')}]`);
                }
            }
        }
    }

    console.log(`[TABULAR PARSER] Found ${itemSection.length} items and ${priceSection.length} prices`);

    // Match items with prices by position
    const maxItems = Math.min(itemSection.length, priceSection.length);
    for (let i = 0; i < maxItems; i++) {
        const itemName = itemSection[i];
        const price = priceSection[i];

        if (itemName && price > 0) {
            // Check for quantity indicators in item name
            let quantity = 1;
            const qtyMatch = itemName.match(/(\d+)\s*[xX]|QTY:?\s*(\d+)/i);
            if (qtyMatch) {
                quantity = parseInt(qtyMatch[1] || qtyMatch[2]);
            }

            items.push({
                name: itemName.replace(/(\d+)\s*[xX]|QTY:?\s*(\d+)/i, '').trim(),
                quantity: quantity,
                price: price / quantity
            });

            console.log(`[TABULAR PARSER] Created item: "${itemName}" -> qty: ${quantity}, unit price: ₱${(price / quantity).toFixed(2)}`);
        }
    }

    console.log(`[TABULAR PARSER] Successfully parsed ${items.length} items from tabular format`);
    return items;
}

async function uploadReceiptImage(file) {
    try {
        const fileName = `receipt_${Date.now()}_${file.name}`;
        
        const { data, error } = await supabaseClient.storage
            .from('receipt-images')
            .upload(fileName, file);
        
        if (error) throw error;
        
        const { data: urlData } = supabaseClient.storage
            .from('receipt-images')
            .getPublicUrl(fileName);
        
        return urlData.publicUrl;
        
    } catch (error) {
        console.error('Error uploading image:', error);
        throw new Error('Failed to upload image: ' + error.message);
    }
}

async function saveReceiptToDatabase(fileName, imageUrl, extractedData, receiptType) {
    const user = await window.authHelpers.getCurrentUser();
    const imageType = window.selectedReceiptFile?.type || 'image/jpeg';

    // Use calculated BIR validation confidence if available, otherwise fallback to 0.85
    const confidenceScore = extractedData.birValidation?.confidence || 0.85;

    const { data: receipt, error: receiptError } = await supabaseClient
        .from('receipt_images')
        .insert([{
            receipt_number: fileName,
            image_path: imageUrl,
            image_type: imageType,
            upload_date: new Date().toISOString(),
            uploaded_by: user.id,
            supplier_id: null,
            total_amount: extractedData.totalAmount,
            receipt_date: extractedData.receiptDate,
            processing_status: 'processing'
        }])
        .select()
        .single();

    if (receiptError) {
        console.error('Receipt insert error:', receiptError);
        throw new Error('Failed to save receipt: ' + receiptError.message);
    }

    const { error: ocrError } = await supabaseClient
        .from('ocr_extracted_data')
        .insert([{
            receipt_image_id: receipt.receipt_image_id,
            raw_text: extractedData.rawText || JSON.stringify(extractedData),
            structured_json: extractedData,
            confidence_score: confidenceScore,
            ocr_engine: 'python_backend',
            extraction_timestamp: new Date().toISOString()
        }]);

    if (ocrError) {
        console.error('OCR data insert error:', ocrError);
        throw new Error('Failed to save OCR data: ' + ocrError.message);
    }

    return receipt.receipt_image_id;
}

function showConfirmationDialog(receiptId, extractedData, receiptType) {
    const birValidation = extractedData.birValidation || { status: 'unknown', confidence: 0.5, lowConfidenceFields: [] };
    const birFields = extractedData.birFields || {};

    const modal = document.createElement('div');
    modal.className = 'modal active';
    modal.innerHTML = `
        <div class="modal-content" style="max-width: 700px; max-height: 90vh; overflow-y: auto;">
            <div class="modal-header">
                <h2>Confirm Receipt Data</h2>
                <button class="modal-close" onclick="this.closest('.modal').remove()">
                    <i class="fas fa-times"></i>
                </button>
            </div>
            <div style="padding: 24px;">
                <div style="background: var(--bg-light); padding: 16px; border-radius: 8px; margin-bottom: 20px;">
                    ${extractedData.storeName ? `
                    <div style="display: flex; justify-content: space-between; margin-bottom: 8px;">
                        <strong>Store:</strong>
                        <span>${extractedData.storeName}</span>
                    </div>
                    ` : ''}
                    <div style="display: flex; justify-content: space-between; margin-bottom: 8px;">
                        <strong>Receipt Type:</strong>
                        <span style="color: ${receiptType === 'inbound' ? 'var(--success)' : 'var(--danger)'}">
                            ${receiptType === 'inbound' ? 'Stock In (Supplier)' : 'Stock Out (Customer)'}
                        </span>
                    </div>
                    <div style="display: flex; justify-content: space-between; margin-bottom: 8px;">
                        <strong>Date:</strong>
                        <span>${extractedData.receiptDate}</span>
                    </div>
                    <div style="display: flex; justify-content: space-between; margin-bottom: 8px;">
                        <strong>Total Amount:</strong>
                        <span style="font-size: 18px; font-weight: 600;">₱${extractedData.totalAmount.toFixed(2)}</span>
                    </div>
                    <div style="display: flex; justify-content: space-between;">
                        <strong>BIR Compliance:</strong>
                        <span style="color: ${birValidation.status === 'compliant' ? 'var(--success)' : birValidation.status === 'partial' ? 'var(--warning)' : birValidation.status === 'non_compliant' ? 'var(--danger)' : 'var(--danger)'}">
                            ${birValidation.status === 'compliant' ? '✓ Compliant' : birValidation.status === 'partial' ? '⚠ Partial' : birValidation.status === 'non_compliant' ? '✗ Non-Compliant' : '✗ Needs Review'} (${(birValidation.confidence * 100).toFixed(0)}%)
                        </span>
                    </div>
                </div>

                ${birValidation.lowConfidenceFields.length > 0 ? `
                <div style="background: #fef3c7; border: 1px solid #f59e0b; padding: 16px; border-radius: 8px; margin-bottom: 20px;">
                    <h4 style="margin: 0 0 12px 0; color: #92400e; font-size: 14px;">
                        <i class="fas fa-exclamation-triangle"></i>
                        Low Confidence Fields (Require Verification)
                    </h4>
                    <div style="display: grid; gap: 8px; font-size: 13px;">
                        ${birValidation.lowConfidenceFields.map(field => `
                            <div style="display: flex; justify-content: space-between; align-items: center;">
                                <span style="font-weight: 500;">${field.field.replace('_', ' ').toUpperCase()}:</span>
                                <span style="color: #92400e;">${field.value || 'Not detected'} (${(field.confidence * 100).toFixed(0)}%)</span>
                            </div>
                        `).join('')}
                    </div>
                </div>
                ` : ''}

                ${Object.keys(birFields).length > 0 ? `
                <div style="background: var(--bg-white); border: 1px solid var(--border-color); padding: 16px; border-radius: 8px; margin-bottom: 20px;">
                    <h4 style="margin: 0 0 12px 0; font-size: 14px; font-weight: 600;">BIR Compliance Fields</h4>
                    <div style="display: grid; grid-template-columns: repeat(auto-fit, minmax(200px, 1fr)); gap: 12px; font-size: 13px;">
                        ${Object.entries(birFields).filter(([key, field]) => field && field.value).map(([key, field]) => `
                            <div style="padding: 8px; background: var(--bg-light); border-radius: 4px;">
                                <div style="font-weight: 500; margin-bottom: 4px;">${key.replace('_', ' ').toUpperCase()}</div>
                                <div style="color: var(--text-secondary);">${field.value}</div>
                                <div style="font-size: 11px; color: ${field.confidence >= 0.8 ? 'var(--success)' : field.confidence >= 0.6 ? 'var(--warning)' : 'var(--danger)'}">
                                    ${(field.confidence * 100).toFixed(0)}% confidence
                                </div>
                            </div>
                        `).join('')}
                    </div>
                </div>
                ` : ''}
                
                <h3 style="font-size: 14px; font-weight: 600; margin-bottom: 12px;">
                    Items Detected (${extractedData.items.length}):
                    <span style="font-size: 12px; font-weight: normal; color: var(--text-secondary); margin-left: 8px;">
                        Review and edit if needed
                    </span>
                </h3>
                
                ${extractedData.items.length === 0 ? `
                    <div style="padding: 40px; text-align: center; color: var(--text-secondary); border: 1px solid var(--border-color); border-radius: 6px;">
                        <i class="fas fa-inbox" style="font-size: 48px; margin-bottom: 12px; opacity: 0.5;"></i>
                        <p>No items detected. The image quality might be poor or the receipt format is not recognized.</p>
                        <button class="btn" onclick="this.closest('.modal').remove()" style="margin-top: 16px;">Try Another Image</button>
                    </div>
                ` : `
                    <div style="max-height: 400px; overflow-y: auto; border: 1px solid var(--border-color); border-radius: 6px;">
                        <table style="width: 100%; border-collapse: collapse;">
                            <thead style="background: var(--bg-light); position: sticky; top: 0; z-index: 1;">
                                <tr>
                                    <th style="padding: 10px; text-align: left; font-size: 12px; font-weight: 600;">Item Name</th>
                                    <th style="padding: 10px; text-align: center; font-size: 12px; font-weight: 600; width: 100px;">Qty</th>
                                    <th style="padding: 10px; text-align: right; font-size: 12px; font-weight: 600; width: 120px;">Unit Price</th>
                                    <th style="padding: 10px; text-align: right; font-size: 12px; font-weight: 600; width: 120px;">Total</th>
                                </tr>
                            </thead>
                            <tbody>
                                ${extractedData.items.map((item, index) => `
                                    <tr style="border-bottom: 1px solid var(--border-color);">
                                        <td style="padding: 10px;">
                                            <input type="text" value="${item.name}" 
                                                id="item-name-${index}"
                                                style="width: 100%; padding: 6px; border: 1px solid var(--border-color); border-radius: 4px; font-size: 13px;">
                                        </td>
                                        <td style="padding: 10px; text-align: center;">
                                            <input type="number" value="${item.quantity}" 
                                                id="item-qty-${index}"
                                                min="1"
                                                onchange="updateItemTotal(${index})"
                                                style="width: 70px; padding: 6px; border: 1px solid var(--border-color); border-radius: 4px; text-align: center; font-size: 13px;">
                                        </td>
                                        <td style="padding: 10px; text-align: right;">
                                            <input type="number" value="${item.price.toFixed(2)}" 
                                                id="item-price-${index}"
                                                step="0.01"
                                                min="0"
                                                onchange="updateItemTotal(${index})"
                                                style="width: 100px; padding: 6px; border: 1px solid var(--border-color); border-radius: 4px; text-align: right; font-size: 13px;">
                                        </td>
                                        <td style="padding: 10px; text-align: right;">
                                            <span id="item-total-${index}" style="font-weight: 500;">₱${(item.quantity * item.price).toFixed(2)}</span>
                                        </td>
                                    </tr>
                                `).join('')}
                            </tbody>
                        </table>
                    </div>
                    
                    <div style="display: flex; gap: 12px; margin-top: 24px; justify-content: flex-end;">
                        <button class="btn" onclick="this.closest('.modal').remove()">Cancel</button>
                        <button class="btn btn-primary" onclick="confirmAndUpdateInventory(${receiptId}, ${extractedData.items.length}, '${receiptType}')">
                            <i class="fas fa-check"></i>
                            Confirm & Update Inventory
                        </button>
                    </div>
                `}
            </div>
        </div>
    `;
    
    document.body.appendChild(modal);
}

window.updateItemTotal = function(index) {
    const qty = parseFloat(document.getElementById(`item-qty-${index}`).value) || 0;
    const price = parseFloat(document.getElementById(`item-price-${index}`).value) || 0;
    const total = qty * price;
    document.getElementById(`item-total-${index}`).textContent = `₱${total.toFixed(2)}`;
};

async function updateInventoryAutomatically(receiptId, extractedData, receiptType) {
    try {
        console.log('Starting automatic inventory update...');

        if (!extractedData.items || extractedData.items.length === 0) {
            console.log('No items to process');
            return;
        }

        for (const item of extractedData.items) {
            await processInventoryItem(item, receiptType, receiptId);
        }

        console.log(`Successfully processed ${extractedData.items.length} items automatically`);

    } catch (error) {
        console.error('Error in automatic inventory update:', error);
        throw error;
    }
}

window.confirmAndUpdateInventory = async function(receiptId, itemCount, receiptType) {
    const modal = document.querySelector('.modal');

    try {
        window.utils.showLoading();
        const items = [];
        for (let i = 0; i < itemCount; i++) {
            const name = document.getElementById(`item-name-${i}`).value.trim();
            const quantity = parseInt(document.getElementById(`item-qty-${i}`).value);
            const price = parseFloat(document.getElementById(`item-price-${i}`).value);

            if (name && quantity > 0 && price >= 0) {
                items.push({ name, quantity, price });
            }
        }

        if (items.length === 0) {
            throw new Error('No valid items to process');
        }

        for (const item of items) {
            await processInventoryItem(item, receiptType, receiptId);
        }
        window.utils.hideLoading();
        modal.remove();
        await loadProcessingHistory();
        window.utils.showToast(`Successfully processed ${items.length} items!`, 'success');
    } catch (error) {
        window.utils.hideLoading();
        console.error('Error updating inventory:', error);
        alert('Error updating inventory: ' + error.message);
    }
};

async function processInventoryItem(item, receiptType, receiptId) {
    const user = await window.authHelpers.getCurrentUser();

    console.log(`[INVENTORY] Processing item: "${item.name}" (qty: ${item.quantity}, price: ${item.price})`);

    // Search for existing product with improved matching
    const normalizedItemName = normalizeProductName(item.name);
    console.log(`[INVENTORY] Normalized item name: "${normalizedItemName}"`);

    // Get all products for matching (remove limit to ensure we check all products)
    let { data: exactMatches } = await supabaseClient
        .from('products')
        .select('product_id, unit_price, product_name, selling_price');

    console.log(`[INVENTORY] Found ${exactMatches?.length || 0} existing products to check`);

    let productId;
    let isNewProduct = false;
    let bestMatch = null;
    let matchConfidence = 0;

    if (exactMatches && exactMatches.length > 0) {
        console.log('[INVENTORY] Checking for matches...');

        // Find best match using normalized name comparison
        for (const product of exactMatches) {
            const normalizedProductName = normalizeProductName(product.product_name);
            console.log(`[INVENTORY] Comparing with existing: "${product.product_name}" -> "${normalizedProductName}"`);

            // Check for exact normalized match first
            if (normalizedProductName === normalizedItemName) {
                console.log(`[INVENTORY] Exact match found!`);
                bestMatch = product;
                matchConfidence = 1.0;
                break;
            }

            // Calculate similarity on normalized names
            const similarity = calculateStringSimilarity(normalizedProductName, normalizedItemName);
            console.log(`[INVENTORY] Similarity score: ${similarity.toFixed(3)}`);

            if (similarity > matchConfidence) {
                matchConfidence = similarity;
                bestMatch = product;
                console.log(`[INVENTORY] New best match with confidence: ${matchConfidence.toFixed(3)}`);
            }
        }

        console.log(`[INVENTORY] Best match confidence: ${matchConfidence.toFixed(3)} (threshold: 0.6)`);

        // Improved matching logic: use different thresholds based on match quality
        let shouldUseMatch = false;

        if (matchConfidence >= 0.8) {
            // High confidence match - definitely use it
            shouldUseMatch = true;
            console.log(`[INVENTORY] High confidence match (${(matchConfidence * 100).toFixed(1)}%)`);
        } else if (matchConfidence >= 0.6) {
            // Medium confidence - use if the names are reasonably similar in length
            const nameLengthDiff = Math.abs(normalizedItemName.length - normalizeProductName(bestMatch.product_name).length);
            const lengthRatio = nameLengthDiff / Math.max(normalizedItemName.length, normalizeProductName(bestMatch.product_name).length);

            if (lengthRatio < 0.3) { // Length difference less than 30%
                shouldUseMatch = true;
                console.log(`[INVENTORY] Medium confidence match (${(matchConfidence * 100).toFixed(1)}%) with acceptable length difference`);
            } else {
                console.log(`[INVENTORY] Medium confidence match rejected due to large length difference (${(lengthRatio * 100).toFixed(1)}%)`);
            }
        } else {
            console.log(`[INVENTORY] Low confidence match (${(matchConfidence * 100).toFixed(1)}%) - not using`);
        }

        if (shouldUseMatch) {
            productId = bestMatch.product_id;
            console.log(`[INVENTORY] Using existing product: ${bestMatch.product_name} (ID: ${productId})`);

            // Update price if significantly different (more than 5% difference)
            const priceDifference = Math.abs(bestMatch.unit_price - item.price) / bestMatch.unit_price;
            console.log(`[INVENTORY] Price difference: ${(priceDifference * 100).toFixed(1)}%`);

            if (priceDifference > 0.05) {
                console.log(`[INVENTORY] Updating price from ${bestMatch.unit_price} to ${item.price}`);
                await supabaseClient
                    .from('products')
                    .update({
                        unit_price: item.price,
                        selling_price: item.price * 1.2 // Default markup
                    })
                    .eq('product_id', productId);
            }
        } else {
            console.log(`[INVENTORY] No good match found, will create new product`);
        }
    }

    if (!productId) {
        // Create new product
        isNewProduct = true;
        console.log(`[INVENTORY] Creating new product: "${item.name}"`);

        const { data: newProduct, error } = await supabaseClient
            .from('products')
            .insert([{
                product_name: item.name,
                unit_price: item.price,
                selling_price: item.price * 1.2, // Default 20% markup
                product_code: `PRD-${Date.now()}-${Math.random().toString(36).substr(2, 4).toUpperCase()}`,
                reorder_level: 10,
                unit_of_measure: 'pcs'
            }])
            .select()
            .single();

        if (error) throw error;
        productId = newProduct.product_id;
        console.log(`[INVENTORY] Created new product with ID: ${productId}`);

        // Initialize stock
        await supabaseClient
            .from('inventory_stock')
            .insert([{
                product_id: productId,
                quantity: 0
            }]);
    }

    // Ensure inventory_stock exists for existing products
    let { data: currentStock } = await supabaseClient
        .from('inventory_stock')
        .select('quantity')
        .eq('product_id', productId)
        .single();

    console.log(`[INVENTORY] Current stock for product ${productId}: ${currentStock?.quantity || 0}`);

    // If inventory_stock doesn't exist for existing product, create it
    if (!currentStock) {
        console.log(`[INVENTORY] Creating inventory_stock record for existing product`);
        await supabaseClient
            .from('inventory_stock')
            .insert([{
                product_id: productId,
                quantity: 0
            }]);
        currentStock = {
            quantity: 0
        };
    }

    // Update stock
    const quantityChange = receiptType === 'inbound' ? item.quantity : -item.quantity;
    const quantityBefore = currentStock.quantity || 0;
    const quantityAfter = Math.max(0, quantityBefore + quantityChange);

    console.log(`[INVENTORY] Stock update: ${quantityBefore} + ${quantityChange} = ${quantityAfter}`);

    await supabaseClient
        .from('inventory_stock')
        .update({
            quantity: quantityAfter,
            last_restock_date: new Date().toISOString()
        })
        .eq('product_id', productId);

    // Record stock movement
    await supabaseClient
        .from('stock_movements')
        .insert([{
            product_id: productId,
            movement_type: receiptType,
            reference_type: 'receipt',
            reference_id: receiptId,
            quantity_change: quantityChange,
            quantity_before: quantityBefore,
            quantity_after: quantityAfter,
            movement_date: new Date().toISOString(),
            performed_by: user.id,
            notes: `OCR processed ${receiptType} - ${isNewProduct ? 'New product created' : 'Existing product updated'}`
        }]);

    console.log(`[INVENTORY] Successfully processed item "${item.name}" (${isNewProduct ? 'NEW' : 'EXISTING'})`);
}

// Normalize product names for better matching
function normalizeProductName(name) {
    if (!name) return '';

    console.log(`[NORMALIZE] Original name: "${name}"`);

    let normalized = name.toLowerCase();
    console.log(`[NORMALIZE] After lowercase: "${normalized}"`);

    // Extract measurements from parentheses and incorporate them
    normalized = normalized.replace(/\(([^)]*)\)/g, (match, content) => {
        console.log(`[NORMALIZE] Found parentheses: "${match}" with content: "${content}"`);
        // If parentheses contain measurements, keep them
        if (/\d+\s*[a-zA-Z]+|\d+[a-zA-Z]+/.test(content)) {
            console.log(`[NORMALIZE] Keeping measurement content: "${content}"`);
            return ' ' + content.trim();
        }
        // Otherwise remove the parentheses content
        console.log(`[NORMALIZE] Removing non-measurement content: "${content}"`);
        return '';
    });
    console.log(`[NORMALIZE] After parentheses processing: "${normalized}"`);

    // Standardize common units
    const unitMappings = {
        'l': 'liter',
        'liter': 'liter',
        'liters': 'liter',
        'kg': 'kilogram',
        'kilogram': 'kilogram',
        'kilograms': 'kilogram',
        'g': 'gram',
        'gram': 'gram',
        'grams': 'gram',
        'ml': 'milliliter',
        'milliliter': 'milliliter',
        'milliliters': 'milliliter',
        'pcs': 'pieces',
        'pieces': 'pieces',
        'pc': 'pieces',
        'pack': 'pack',
        'packs': 'pack',
        'box': 'box',
        'boxes': 'box',
        'can': 'can',
        'cans': 'can',
        'bottle': 'bottle',
        'bottles': 'bottle'
    };

    // Replace units
    for (const [abbrev, full] of Object.entries(unitMappings)) {
        const regex = new RegExp(`\\b${abbrev}\\b`, 'g');
        if (regex.test(normalized)) {
            console.log(`[NORMALIZE] Replacing unit "${abbrev}" with "${full}"`);
            normalized = normalized.replace(regex, full);
        }
    }
    console.log(`[NORMALIZE] After unit standardization: "${normalized}"`);

    // Remove extra spaces and trim
    normalized = normalized.replace(/\s+/g, ' ').trim();
    console.log(`[NORMALIZE] Final normalized name: "${normalized}"`);

    return normalized;
}

// Helper function for string similarity calculation
function calculateStringSimilarity(str1, str2) {
    const longer = str1.length > str2.length ? str1 : str2;
    const shorter = str1.length > str2.length ? str2 : str1;

    if (longer.length === 0) return 1.0;

    const distance = levenshteinDistance(longer, shorter);
    return (longer.length - distance) / longer.length;
}

function levenshteinDistance(str1, str2) {
    const matrix = [];

    for (let i = 0; i <= str2.length; i++) {
        matrix[i] = [i];
    }

    for (let j = 0; j <= str1.length; j++) {
        matrix[0][j] = j;
    }

    for (let i = 1; i <= str2.length; i++) {
        for (let j = 1; j <= str1.length; j++) {
            if (str2.charAt(i - 1) === str1.charAt(j - 1)) {
                matrix[i][j] = matrix[i - 1][j - 1];
            } else {
                matrix[i][j] = Math.min(
                    matrix[i - 1][j - 1] + 1, // substitution
                    matrix[i][j - 1] + 1,     // insertion
                    matrix[i - 1][j] + 1      // deletion
                );
            }
        }
    }

    return matrix[str2.length][str1.length];
}

// Global variables to store current processed data
let currentExtractedData = null;
let currentReceiptType = null;
let currentReceiptId = null;

// Display processed receipt with all BIR fields
function displayProcessedReceipt(extractedData, receiptType, receiptId = null) {
    try {
        const displayDiv = document.getElementById('processed-receipt-display');
        if (!displayDiv) {
            console.error('Processed receipt display element not found');
            return;
        }

        const birFields = extractedData.birFields || {};
        const birValidation = extractedData.birValidation || { status: 'unknown', confidence: 0.5 };

        // Store data globally for confirmation
        currentExtractedData = extractedData;
        currentReceiptType = receiptType;
        currentReceiptId = receiptId;

        // Update compliance overview with error handling
        try {
            updateComplianceOverview(birValidation);
        } catch (error) {
            console.error('Error updating compliance overview:', error);
            // Fallback display
            const indicator = document.getElementById('compliance-indicator');
            const confidence = document.getElementById('overall-confidence');
            if (indicator) indicator.textContent = 'Error loading compliance status';
            if (confidence) confidence.textContent = 'Confidence: N/A';
        }

        // Populate all BIR sections with error handling
        try {
            populateSellerInfo(birFields);
            populateBuyerInfo(birFields, extractedData.totalAmount || 0);
            populateTransactionInfo(birFields);
            populateGoodsInfo(birFields);
            populateVATInfo(birFields);
            populateComplianceInfo(birFields);
        } catch (error) {
            console.error('Error populating BIR sections:', error);
            window.utils.showToast('Some BIR information could not be displayed properly.', 'warning');
        }

        // Show the display
        displayDiv.style.display = 'block';
        displayDiv.scrollIntoView({ behavior: 'smooth' });

    } catch (error) {
        console.error('Error displaying processed receipt:', error);
        window.utils.showToast('Error displaying receipt information. Please try again.', 'error');
    }
}

// Update BIR compliance overview
function updateComplianceOverview(birValidation) {
    const indicator = document.getElementById('compliance-indicator');
    const confidence = document.getElementById('overall-confidence');

    let statusText = 'Unknown';
    let statusClass = 'unknown';

    if (birValidation.status === 'compliant') {
        statusText = '✓ BIR Compliant';
        statusClass = 'compliant';
    } else if (birValidation.status === 'partial') {
        statusText = '⚠ Partial Compliance';
        statusClass = 'partial';
    } else if (birValidation.status === 'needs_review') {
        statusText = '⚠ Needs Review';
        statusClass = 'needs-review';
    } else if (birValidation.status === 'non_compliant') {
        statusText = '✗ Non-Compliant';
        statusClass = 'non-compliant';
    }

    indicator.textContent = statusText;
    indicator.className = `compliance-indicator ${statusClass}`;

    confidence.textContent = `Overall Confidence: ${(birValidation.confidence * 100).toFixed(0)}%`;
}

// Create a BIR field element
function createBirField(label, value, confidence) {
    const fieldDiv = document.createElement('div');
    fieldDiv.className = 'bir-field';

    const labelDiv = document.createElement('div');
    labelDiv.className = 'bir-field-label';
    labelDiv.textContent = label;

    const valueDiv = document.createElement('div');
    valueDiv.className = `bir-field-value ${!value || value === '' ? 'bir-field-empty' : ''}`;
    valueDiv.textContent = value || 'Not detected';

    const confidenceDiv = document.createElement('div');
    confidenceDiv.className = `bir-field-confidence ${getConfidenceClass(confidence)}`;
    confidenceDiv.innerHTML = `<i class="fas fa-check-circle"></i> ${(confidence * 100).toFixed(0)}%`;

    fieldDiv.appendChild(labelDiv);
    fieldDiv.appendChild(valueDiv);
    fieldDiv.appendChild(confidenceDiv);

    return fieldDiv;
}

// Get confidence class based on score
function getConfidenceClass(confidence) {
    if (confidence >= 0.8) return 'high';
    if (confidence >= 0.6) return 'medium';
    return 'low';
}

// Populate seller information section
function populateSellerInfo(birFields) {
    const container = document.getElementById('seller-info-grid');
    container.innerHTML = '';

    const fields = [
        { key: 'seller_registered_name', label: 'Registered Name' },
        { key: 'seller_business_style', label: 'Business Style' },
        { key: 'seller_address', label: 'Address' },
        { key: 'seller_tin', label: 'TIN' }
    ];

    fields.forEach(field => {
        const data = birFields[field.key] || { value: '', confidence: 0.0 };
        container.appendChild(createBirField(field.label, data.value, data.confidence));
    });
}

// Confirm and update inventory from the processed receipt display
async function confirmAndUpdateInventoryFromDisplay() {
    if (!currentExtractedData || !currentReceiptType) {
        window.utils.showToast('No receipt data available', 'error');
        return;
    }

    const confirmBtn = document.getElementById('confirm-inventory-update');
    const originalText = confirmBtn.innerHTML;
    confirmBtn.innerHTML = '<i class="fas fa-spinner fa-spin"></i> Updating...';
    confirmBtn.disabled = true;

    try {
        // If we don't have a receipt ID yet, we need to save to database first
        if (!currentReceiptId) {
            // This shouldn't happen in the new flow, but keeping as fallback
            throw new Error('Receipt not saved to database yet');
        }

        // Update inventory automatically
        await updateInventoryAutomatically(currentReceiptId, currentExtractedData, currentReceiptType);

        // Get item count before clearing data
        const itemCount = currentExtractedData.items.length;

        // Hide the display
        document.getElementById('processed-receipt-display').style.display = 'none';

        // Clear stored data
        currentExtractedData = null;
        currentReceiptType = null;
        currentReceiptId = null;

        // Reload processing history
        await loadProcessingHistory();

        // Show success message
        window.utils.showToast(`Successfully updated inventory with ${itemCount} items!`, 'success');

    } catch (error) {
        console.error('Error updating inventory:', error);
        window.utils.showToast('Error updating inventory: ' + error.message, 'error');
    } finally {
        confirmBtn.innerHTML = originalText;
        confirmBtn.disabled = false;
    }
}

// Populate buyer information section
function populateBuyerInfo(birFields, totalAmount) {
    const section = document.getElementById('buyer-info-section');
    const container = document.getElementById('buyer-info-grid');

    // Show buyer info only if total sales >= ₱1,000
    if (totalAmount >= 1000) {
        section.style.display = 'block';
        container.innerHTML = '';

        const fields = [
            { key: 'buyer_name', label: 'Name' },
            { key: 'buyer_address', label: 'Address' },
            { key: 'buyer_tin', label: 'TIN' }
        ];

        fields.forEach(field => {
            const data = birFields[field.key] || { value: '', confidence: 0.0 };
            container.appendChild(createBirField(field.label, data.value, data.confidence));
        });
    } else {
        section.style.display = 'none';
    }
}

// Populate transaction details section
function populateTransactionInfo(birFields) {
    const container = document.getElementById('transaction-info-grid');
    container.innerHTML = '';

    const fields = [
        { key: 'transaction_date', label: 'Date' },
        { key: 'receipt_serial', label: 'Receipt Serial' },
        { key: 'atp_number', label: 'ATP Number' },
        { key: 'document_type', label: 'Document Type' }
    ];

    fields.forEach(field => {
        const data = birFields[field.key] || { value: '', confidence: 0.0 };
        container.appendChild(createBirField(field.label, data.value, data.confidence));
    });
}

// Populate goods/services section
function populateGoodsInfo(birFields) {
    const container = document.getElementById('goods-info-grid');
    container.innerHTML = '';

    const fields = [
        { key: 'goods_description', label: 'Description' },
        { key: 'goods_quantity', label: 'Quantity' },
        { key: 'unit_cost', label: 'Unit Cost' },
        { key: 'total_sales_amount', label: 'Total Sales Amount' }
    ];

    fields.forEach(field => {
        const data = birFields[field.key] || { value: '', confidence: 0.0 };
        let displayValue = data.value;
        if (field.key === 'total_sales_amount' && typeof data.value === 'number') {
            displayValue = `₱${data.value.toFixed(2)}`;
        }
        container.appendChild(createBirField(field.label, displayValue, data.confidence));
    });
}

// Populate VAT information section
function populateVATInfo(birFields) {
    const container = document.getElementById('vat-info-grid');
    container.innerHTML = '';

    const fields = [
        { key: 'vat_amount', label: 'VAT Amount' },
        { key: 'vat_registration_status', label: 'Registration Status' },
        { key: 'vat_tin', label: 'VAT TIN' }
    ];

    fields.forEach(field => {
        const data = birFields[field.key] || { value: '', confidence: 0.0 };
        let displayValue = data.value;
        if (field.key === 'vat_amount' && typeof data.value === 'number') {
            displayValue = `₱${data.value.toFixed(2)}`;
        }
        container.appendChild(createBirField(field.label, displayValue, data.confidence));
    });

    // Add VAT breakdown if available
    const vatBreakdown = birFields.vat_breakdown || {};
    const breakdownFields = [
        { key: 'vatable_sales', label: 'Vatable Sales' },
        { key: 'vat_exempt', label: 'VAT Exempt' },
        { key: 'zero_rated', label: 'Zero Rated' }
    ];

    breakdownFields.forEach(field => {
        const data = vatBreakdown[field.key] || { value: '', confidence: 0.0 };
        let displayValue = data.value;
        if (typeof data.value === 'number') {
            displayValue = `₱${data.value.toFixed(2)}`;
        }
        container.appendChild(createBirField(field.label, displayValue, data.confidence));
    });
}

// Populate compliance section
function populateComplianceInfo(birFields) {
    const container = document.getElementById('compliance-info-grid');
    container.innerHTML = '';

    const fields = [
        { key: 'authorized_signatory', label: 'Authorized Signatory' },
        { key: 'software_accreditation', label: 'Software Accreditation' },
        { key: 'bir_compliance_indicator', label: 'BIR Compliance Indicator' }
    ];

    fields.forEach(field => {
        const data = birFields[field.key] || { value: '', confidence: 0.0 };
        container.appendChild(createBirField(field.label, data.value, data.confidence));
    });
}

async function loadProcessingHistory() {
    try {
        const { data: receipts } = await supabaseClient
            .from('receipt_images')
            .select(`
                receipt_image_id,
                receipt_number,
                image_path,
                upload_date,
                total_amount,
                receipt_date,
                ocr_data:ocr_extracted_data(structured_json, confidence_score)
            `)
            .order('upload_date', { ascending: false })
            .limit(20);
        
        const container = document.getElementById('receipts-container');
        
        if (!receipts || receipts.length === 0) {
            container.innerHTML = '<p style="text-align: center; color: var(--text-secondary); grid-column: 1/-1; padding: 40px;">No receipts processed yet</p>';
            return;
        }
        
        container.innerHTML = receipts.map(receipt => {
            const uploadDate = new Date(receipt.upload_date).toLocaleString();
            const extractedData = receipt.ocr_data?.[0]?.structured_json || {};
            const itemCount = extractedData.items?.length || 0;
            const total = receipt.total_amount || extractedData.totalAmount || 0;
            const confidence = receipt.ocr_data?.[0]?.confidence_score || 0;
            const birValidation = extractedData.birValidation || { status: 'unknown' };

            return `
                <div style="background: var(--bg-white); border: 1px solid var(--border-color); border-radius: 8px; padding: 16px;">
                    <div style="display: flex; align-items: center; gap: 12px; margin-bottom: 12px;">
                        <i class="fas fa-receipt" style="font-size: 24px; color: var(--primary-color);"></i>
                        <div style="flex: 1;">
                            <div style="font-size: 14px; font-weight: 500;">
                                ${extractedData.storeName || receipt.receipt_number || `Receipt #${receipt.receipt_image_id}`}
                            </div>
                            <div style="font-size: 12px; color: var(--text-secondary);">${uploadDate}</div>
                        </div>
                        <span class="status-badge status-in">Processed</span>
                    </div>
                    <div style="padding-top: 12px; border-top: 1px solid var(--border-color);">
                        <div style="display: flex; justify-content: space-between; font-size: 13px; margin-bottom: 4px;">
                            <span style="color: var(--text-secondary);">Items:</span>
                            <strong>${itemCount}</strong>
                        </div>
                        <div style="display: flex; justify-content: space-between; font-size: 13px; margin-bottom: 4px;">
                            <span style="color: var(--text-secondary);">Total:</span>
                            <strong>₱${total.toFixed(2)}</strong>
                        </div>
                        <div style="display: flex; justify-content: space-between; font-size: 12px; margin-bottom: 4px;">
                            <span style="color: var(--text-secondary);">OCR Confidence:</span>
                            <span style="color: var(--${confidence >= 0.8 ? 'success' : confidence >= 0.6 ? 'warning' : 'danger'});">${(confidence * 100).toFixed(0)}%</span>
                        </div>
                        <div style="display: flex; justify-content: space-between; font-size: 12px;">
                            <span style="color: var(--text-secondary);">BIR Status:</span>
                            <span style="color: var(--${birValidation.status === 'compliant' ? 'success' : birValidation.status === 'partial' ? 'warning' : birValidation.status === 'non_compliant' ? 'danger' : 'danger'});">
                                ${birValidation.status === 'compliant' ? '✓ Compliant' : birValidation.status === 'partial' ? '⚠ Partial' : birValidation.status === 'non_compliant' ? '✗ Non-Compliant' : '✗ Review'}
                            </span>
                        </div>
                    </div>
                </div>
            `;
        }).join('');
        
    } catch (error) {
        console.error('Error loading processing history:', error);
    }
}