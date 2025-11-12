(function initSavBadge() {
  if (typeof window === 'undefined') return;
  const ID = 'sav-edit-badge';

  // Always show on load (no localStorage check)
  if (document.getElementById(ID)) return;

  function build() {
    const wrap = document.createElement('div');
    wrap.id = ID;
    Object.assign(wrap.style, {
      position: 'fixed',
      bottom: '16px',
      right: '16px',
      zIndex: '2147483647',
      fontFamily: 'system-ui,-apple-system,BlinkMacSystemFont,"Segoe UI",Roboto,"Helvetica Neue",Arial,sans-serif',
      lineHeight: '1',
      display: 'flex',
      alignItems: 'center',
      background: '#0F0F10',
      color: '#ffffff',
      borderRadius: '10px',
      padding: '10px 14px 10px 12px',
      boxShadow: '0 4px 14px rgba(0,0,0,0.45)',
      fontSize: '13px',
      fontWeight: '500',
      gap: '6px',
      cursor: 'pointer',
      WebkitFontSmoothing: 'antialiased',
      transition: 'box-shadow .25s ease, transform .25s ease'
    });

    wrap.addEventListener('mouseenter', () => {
      wrap.style.boxShadow = '0 6px 20px rgba(0,0,0,0.55)';
      wrap.style.transform = 'translateY(-2px)';
    });
    wrap.addEventListener('mouseleave', () => {
      wrap.style.boxShadow = '0 4px 14px rgba(0,0,0,0.45)';
      wrap.style.transform = 'translateY(0)';
    });

    const link = document.createElement('a');
    link.href = 'https://sav.com';
    link.target = '_blank';
    link.rel = 'noopener noreferrer';
    Object.assign(link.style, {
      display: 'inline-flex',
      alignItems: 'center',
      gap: '6px',
      textDecoration: 'none',
      color: 'inherit'
    });

    const textPrefix = document.createElement('span');
    textPrefix.textContent = 'Made with';

    const logoWrap = document.createElement('span');
    Object.assign(logoWrap.style, {
      display: 'inline-flex',
      alignItems: 'center',
      gap: '4px'
    });

    const img = document.createElement('img');
    img.src = '/sav_favicon.svg';
    img.alt = 'Sav';
    Object.assign(img.style, {
      height: '18px',
      width: 'auto',
      display: 'block'
    });

    const brand = document.createElement('span');
    brand.textContent = 'Sav';
    Object.assign(brand.style, {
      fontWeight: '600',
      background: 'linear-gradient(90deg,#008BE9,#00E998)',
      WebkitBackgroundClip: 'text',
      backgroundClip: 'text',
      color: 'transparent'
    });

    logoWrap.appendChild(img);
    logoWrap.appendChild(brand);
    link.appendChild(textPrefix);
    link.appendChild(logoWrap);
    
    wrap.appendChild(link);

    wrap.style.opacity = '0';
    wrap.style.transform = 'translateY(8px)';
    setTimeout(() => {
      wrap.style.transition = 'opacity .35s cubic-bezier(.4,0,.2,1), transform .35s cubic-bezier(.4,0,.2,1)';
      wrap.style.opacity = '1';
      wrap.style.transform = 'translateY(0)';
    }, 30);

    document.body.appendChild(wrap);
  }

  // Only build if parent domain ends with .sav.case
  try {
    const parentHostname = (window.parent !== window)
      ? window.parent.location.hostname
      : window.location.hostname;
    if (!parentHostname.endsWith('.sav.case')
      || parentHostname.endsWith('.sav.com')
    ) {
      // Do not show badge
        return;
      }
  } catch (e) {
    // Cross-origin iframe - cannot access parent URL
    console.warn('Cannot access parent URL (cross-origin):', e.message);
    return;
  }

  if (document.readyState === 'loading') {
    document.addEventListener('DOMContentLoaded', build);
  } else {
    build();
  }
})();