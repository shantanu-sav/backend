"""
Inspector prompt for efficient element targeting and modification
"""

class InspectorPrompt:
    """Prompt builder for precise element targeting and modification"""
    
    @staticmethod
    def get_element_targeting_prompt(selected_element: dict) -> str:
        """
        Build efficient element targeting prompt for precise modifications
        
        Args:
            selected_element: Dictionary containing element data attributes and info
            
        Returns:
            Formatted prompt string for precise element targeting
        """
        element_info = f"""
        EFFICIENT CATCHING - TARGET ELEMENT:
        - data-component-path: {selected_element.get('data-component-path', 'data attributes not available')}
        - data-component-line: {selected_element.get('data-component-line', 'data attributes not available')}
        - data-component-id: {selected_element.get('data-component-id', 'data attributes not available')}
        - HTML TAG: {selected_element.get('tag', 'data attributes not available')}
        Update this specific element only and user requested changes. Use the data attributes for precise targeting."""       
         
        return element_info
