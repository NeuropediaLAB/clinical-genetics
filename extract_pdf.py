#!/usr/bin/env python3
"""Extract text from PDFs and convert to Markdown files."""

import os
import re
from pypdf import PdfReader

def clean_text(text):
    """Clean extracted PDF text for better readability."""
    # Remove form feed characters
    text = text.replace('\f', '\n')
    
    # Replace multiple newlines with double newline (paragraph break)
    text = re.sub(r'\n{3,}', '\n\n', text)
    
    # Clean up spaces around line breaks but keep paragraph structure
    lines = text.split('\n')
    cleaned_lines = []
    for line in lines:
        # Strip trailing whitespace
        line = line.rstrip()
        if line:
            cleaned_lines.append(line)
    
    return '\n'.join(cleaned_lines)


def extract_pdf_to_md(pdf_path, md_path):
    """Extract text from a PDF file and save as Markdown."""
    print(f"Processing: {os.path.basename(pdf_path)}")
    
    reader = PdfReader(pdf_path)
    num_pages = len(reader.pages)
    print(f"  Pages: {num_pages}")
    
    all_text = []
    
    for i, page in enumerate(reader.pages):
        text = page.extract_text()
        if text:
            text = clean_text(text)
            all_text.append(f"\n--- Page {i+1} ---\n{text}")
    
    full_text = ''.join(all_text)
    
    # Write to markdown file
    with open(md_path, 'w', encoding='utf-8') as f:
        f.write(full_text)
    
    size_kb = os.path.getsize(md_path) / 1024
    print(f"  Output: {md_path} ({size_kb:.1f} KB)")
    return full_text


if __name__ == '__main__':
    base_dir = '/workspace/clinical genetic algorythms'
    
    pdf_files = [
        "The Bedside Dysmorphologist.pdf",
        "[Oxford Desk Reference Series] Helen Valerie Firth, Jane Alison Hurst - Oxford Desk Reference_ Clinical Genetics and Genomics (2017, Oxford University Press).pdf"
    ]
    
    md_outputs = [
        "the_bedside_dysmorphologist.md",
        "oxford_clinical_genetics_genomics.md"
    ]
    
    for pdf_file, md_file in zip(pdf_files, md_outputs):
        pdf_path = os.path.join(base_dir, pdf_file)
        md_path = os.path.join(base_dir, md_file)
        
        if not os.path.exists(pdf_path):
            print(f"ERROR: PDF not found: {pdf_path}")
            continue
            
        extract_pdf_to_md(pdf_path, md_path)
        print()
    
    print("Extraction complete!")
