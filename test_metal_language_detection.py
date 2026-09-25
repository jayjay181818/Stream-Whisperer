#!/usr/bin/env python3
"""
Test Metal Language Detection Fix

This script tests the language normalization logic that should be applied
in Metal mode to ensure English text shows in white color.
"""

import sys

if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")


def test_language_normalization():
    """Test the language normalization logic"""
    
    def normalize_language_code(decoded_language):
        """Normalize language code for consistent GUI behavior"""
        # Apply comprehensive language normalization for GUI consistency
        original_lang = decoded_language  # For debugging
        if decoded_language:
            # Remove any extra formatting or brackets first
            decoded_language = decoded_language.strip('()[]')
            # Handle common English language codes and variants
            if decoded_language.lower() in ['english', 'en', 'en-us', 'en-gb', 'en-au', 'en-ca']:
                decoded_language = 'en'
            else:
                # Handle other common formatting issues
                decoded_language = decoded_language.lower().strip()
        
        # Debug logging to track language detection
        if original_lang != decoded_language:
            print(f"Language normalized: '{original_lang}' → '{decoded_language}'")
        
        return decoded_language
    
    def test_get_colored_text(text, language):
        """Test the color logic"""
        # If no language detected or English, return white text
        if not language or language.lower() == 'en':
            print(f"  → WHITE text for language='{language}'")
            return f'<span style="color: white;">{text}</span>'
        
        print(f"  → GREEN text for language='{language}'")
        return f'<span style="color: green;">{text}</span>'
    
    # Test cases that Metal/whisper.cpp might return
    test_cases = [
        "english",     # Common Metal API return
        "English", 
        "ENGLISH",
        "(english)",   # Bracketed format
        "[english]",   # Square bracketed
        "en",          # Standard code
        "EN",          # Uppercase 
        "en-us",       # With region
        "en-gb",       # British English
        "(en)",        # Bracketed standard
        "[en]",        # Square bracketed standard
        "fr",          # French (should stay green)
        "de",          # German (should stay green)
        "spanish",     # Spanish (should stay green)
        "",            # Empty (should be white)
        None           # None (should be white)
    ]
    
    print("🧪 Testing Metal Language Detection Normalization")
    print("=" * 50)
    
    for test_lang in test_cases:
        if test_lang is None:
            normalized = None
        else:
            normalized = normalize_language_code(test_lang)
        
        print(f"Input: '{test_lang}' → Normalized: '{normalized}'")
        test_get_colored_text("Sample text", normalized)
        print()
    
    print("✅ Test completed!")
    print()
    print("Expected Results:")
    print("- All English variants should normalize to 'en' → WHITE text")
    print("- All foreign languages should stay as-is → GREEN text")
    print("- Empty/None should → WHITE text")

if __name__ == "__main__":
    test_language_normalization()
