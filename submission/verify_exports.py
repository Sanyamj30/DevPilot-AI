import os
import sys
from pptx import Presentation
import pypdf

files = {
    'submission/research_paper/DEV_PILOT_RESEARCH_PAPER.pdf': {'min_pages': 10, 'max_pages': 25},
    'submission/viva/FINAL_NUMBERS_SHEET.pdf': {'min_pages': 3, 'max_pages': 10},
    'submission/viva/VIVA_MASTER.pdf': {'min_pages': 8, 'max_pages': 20},
    'submission/presentation/DEV_PILOT_PRESENTATION.pptx': {'expected_slides': 15}
}

print('=== 1. FILE EXISTENCE & NON-ZERO SIZE AUDIT ===')
all_passed = True
for path in files:
    exists = os.path.exists(path)
    size = os.path.getsize(path) if exists else 0
    print(f'  {path}: exists={exists}, size={size:,} bytes')
    if not exists or size == 0:
        print(f'  ERROR: {path} is missing or empty!')
        all_passed = False

print('\n=== 2. PPTX STRUCTURE & SLIDE COUNT AUDIT ===')
pptx_path = 'submission/presentation/DEV_PILOT_PRESENTATION.pptx'
if os.path.exists(pptx_path):
    try:
        prs = Presentation(pptx_path)
        slide_count = len(prs.slides)
        print(f'  Total slides in PPTX: {slide_count}')
        for idx, slide in enumerate(prs.slides, 1):
            texts = [shape.text.strip().replace('\n', ' ') for shape in slide.shapes if shape.has_text_frame and shape.text.strip()]
            first_title = texts[0] if texts else '(No text)'
            num_shapes = len(slide.shapes)
            print(f'    Slide {idx:02d}: {num_shapes} shapes | "{first_title[:75]}"')
        
        expected_slides = files[pptx_path]['expected_slides']
        if slide_count != expected_slides:
            print(f'  ERROR: Expected exactly {expected_slides} slides, got {slide_count}!')
            all_passed = False
        else:
            print(f'  SUCCESS: Exactly {expected_slides} slides verified.')
    except Exception as e:
        print(f'  ERROR: Failed to parse PPTX: {e}')
        all_passed = False
else:
    all_passed = False

print('\n=== 3. PDF PAGE COUNT & TEXT EXTRACTABILITY AUDIT ===')
for path, rules in files.items():
    if not path.endswith('.pdf'):
        continue
    if not os.path.exists(path):
        continue
    
    try:
        reader = pypdf.PdfReader(path)
        page_count = len(reader.pages)
        min_p = rules['min_pages']
        max_p = rules['max_pages']
        print(f'\n  Inspecting {path}:')
        print(f'    Total pages: {page_count} (Allowed range: {min_p} - {max_p})')
        
        if not (min_p <= page_count <= max_p):
            print(f'    ERROR: Page count {page_count} outside expected range [{min_p}, {max_p}]!')
            all_passed = False
        
        total_extracted_chars = 0
        blank_pages = []
        for p_idx, page in enumerate(reader.pages, 1):
            text = page.extract_text() or ''
            char_count = len(text.strip())
            total_extracted_chars += char_count
            if char_count < 20:
                blank_pages.append(p_idx)
        
        print(f'    Total extractable text: {total_extracted_chars:,} characters')
        if blank_pages:
            print(f'    ERROR: Pages with minimal/no extractable text: {blank_pages}')
            all_passed = False
        else:
            print(f'    SUCCESS: All {page_count} pages contain readable, extractable text.')
            
    except Exception as e:
        print(f'    ERROR: Failed to read PDF {path}: {e}')
        all_passed = False

print('\n' + '=' * 50)
if all_passed:
    print('ALL EXPORT DELIVERABLES VERIFIED SUCCESSFULLY (EXIT CODE 0).')
    sys.exit(0)
else:
    print('EXPORT DELIVERABLE VERIFICATION FAILED (EXIT CODE 1).')
    sys.exit(1)
