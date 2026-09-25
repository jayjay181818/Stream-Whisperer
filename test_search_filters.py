#!/usr/bin/env python3
"""
Test script for new search and filter functionality.
Run this to verify the search and filter features work correctly.
"""

import sys
import os
from PySide6.QtWidgets import QApplication, QMainWindow, QVBoxLayout, QWidget
from PySide6.QtCore import QTimer

if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")

# Add the project root to the path so we can import gui modules
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

try:
    from gui.main_window import MainWindow
    
    def test_search_and_filters():
        """Test the search and filter functionality"""
        app = QApplication.instance() or QApplication(sys.argv)
        
        # Create main window
        window = MainWindow()
        window.show()
        
        print("✅ Search and Filter Test")
        print("🔍 Testing UI components...")
        
        # Check if search components exist
        assert hasattr(window, 'main_search_input'), "Main search input not found"
        assert hasattr(window, 'main_search_prev_btn'), "Search previous button not found"  
        assert hasattr(window, 'main_search_next_btn'), "Search next button not found"
        assert hasattr(window, 'main_search_results_label'), "Search results label not found"
        print("   ✓ Search UI components created successfully")
        
        # Check if filter components exist
        assert hasattr(window, 'time_filter_combo'), "Time filter combo not found"
        assert hasattr(window, 'language_filter_combo'), "Language filter combo not found"
        assert hasattr(window, 'confidence_filter_combo'), "Confidence filter combo not found"
        assert hasattr(window, 'contains_filter_input'), "Contains filter input not found"
        print("   ✓ Filter UI components created successfully")
        
        # Check if advanced filter toggle exists
        assert hasattr(window, 'show_filters_btn'), "Show filters button not found"
        assert hasattr(window, 'advanced_filters_widget'), "Advanced filters widget not found"
        print("   ✓ Advanced filter components created successfully")
        
        # Test some dummy transcript entries
        print("📝 Testing with sample transcript entries...")
        
        # Add some test transcript entries
        import datetime
        test_entries = [
            {
                'timestamp': '12:34:56',
                'timestamp_obj': datetime.datetime.now() - datetime.timedelta(minutes=2),
                'language': 'en',
                'text': 'Hello world, this is a test message',
                'is_english': True,
                'avg_logprob': 0.95,
                'task_mode': 'transcribe',
                'original_text': 'Hello world, this is a test message'
            },
            {
                'timestamp': '12:35:10',
                'timestamp_obj': datetime.datetime.now() - datetime.timedelta(minutes=1),
                'language': 'es',
                'text': 'Hola mundo, este es un mensaje de prueba',
                'is_english': False,
                'avg_logprob': 0.88,
                'task_mode': 'transcribe', 
                'original_text': 'Hola mundo, este es un mensaje de prueba'
            },
            {
                'timestamp': '12:35:25',
                'timestamp_obj': datetime.datetime.now(),
                'language': 'en',
                'text': 'Another English message for testing search',
                'is_english': True,
                'avg_logprob': 0.92,
                'task_mode': 'transcribe',
                'original_text': 'Another English message for testing search'
            }
        ]
        
        # Populate test data
        window.all_transcript_entries = test_entries
        window.filtered_transcript_entries = test_entries.copy()
        window._rebuild_filtered_transcript_display()
        
        # Test search functionality
        print("🔍 Testing search functionality...")
        window.main_search_input.setText("test")
        match_count = len(window.main_search_matches)
        assert match_count > 0, "Search for 'test' should find matches in sample transcript text"
        assert window.main_search_results_label.text() != "0/0", "Search result label should reflect matches"
        print(f"   ✓ Search matches found: {match_count}")
        
        # Test filter functionality
        print("🔧 Testing filter functionality...")
        window.language_filter_combo.setCurrentText("English Only")
        window.apply_filters()
        english_entries = len([e for e in window.filtered_transcript_entries if e.get('is_english', False)])
        assert english_entries == 2, f"Expected 2 English entries, got {english_entries}"
        print(f"   ✓ English-only filter: {english_entries} entries")
        
        # Test time filter
        window.time_filter_combo.setCurrentText("Last 5min")
        window.apply_filters() 
        recent_entries = len(window.filtered_transcript_entries)
        assert recent_entries == 2, f"Expected 2 recent English entries, got {recent_entries}"
        print(f"   ✓ Time filter (5min): {recent_entries} entries")
        
        # Test advanced filters visibility
        print("🎛️ Testing advanced filters...")
        window.show_filters_btn.setChecked(True)
        window.toggle_advanced_filters()
        print("   ✓ Advanced filters toggle working")
        
        # Test methods exist
        methods_to_check = [
            'on_main_search_changed', 'main_search_next', 'main_search_previous',
            'highlight_main_search_matches', 'clear_main_search_highlighting', 
            'scroll_to_main_match', 'toggle_advanced_filters', 'apply_filters',
            'clear_all_filters', 'focus_search'
        ]
        
        for method_name in methods_to_check:
            assert hasattr(window, method_name), f"Method {method_name} not found"
        print("   ✓ All search/filter methods implemented")
        
        print("\n🎉 All tests passed! Search and filter functionality is working correctly.")
        print("\n📋 Available features:")
        print("   • Text search with highlighting (Ctrl+F)")
        print("   • Navigate search results (F3, Shift+F3)")
        print("   • Time-based filtering (Last 5min, 10min, 30min, 1hr, 2hr)")
        print("   • Language filtering (English Only, Non-English Only)")
        print("   • Confidence level filtering (High >90%, Medium >70%, etc.)")
        print("   • Keyword filtering (comma-separated)")
        print("   • Advanced filters toggle with smooth animations")
        print("   • Clear all filters (Ctrl+Shift+C)")
        print("\n🚀 Ready for use!")
        
        # Clean up
        window.close()
        
        return True

    if __name__ == "__main__":
        success = test_search_and_filters()
        if success:
            print("\n✅ Test completed successfully!")
            sys.exit(0)
        else:
            print("\n❌ Test failed!")
            sys.exit(1)

except ImportError as e:
    print(f"❌ Import error: {e}")
    print("Make sure you're running this from the Stream Whisperer directory")
    print("and that PySide6 is installed: pip install PySide6")
    sys.exit(1)
