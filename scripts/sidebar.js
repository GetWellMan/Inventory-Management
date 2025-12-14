const sidebarConfig = [
    {
        id: 'dashboard',
        title: 'Dashboard',
        icon: 'fas fa-tachometer-alt',
        path: 'pages/dashboard.html',
        permission: ['admin', 'manager']
    },
    {
        id: 'inventory',
        title: 'Inventory Management',
        icon: 'fas fa-box',
        path: 'pages/inventory.html',
        permission: ['admin', 'manager', 'cashier', 'staff']
    },
    {
        id: 'ocr',
        title: 'OCR Processing',
        icon: 'fas fa-file-invoice',
        path: 'pages/ocr.html',
        permission: ['admin', 'manager', 'cashier', 'staff']
    },
    {
        id: 'reports',
        title: 'Reports',
        icon: 'fas fa-file-alt',
        path: 'pages/reports.html',
        permission: ['admin', 'manager']
    },
    {
        id: 'users',
        title: 'User Management',
        icon: 'fas fa-users',
        path: 'pages/users.html',
        permission: ['admin', 'manager']
    },
    {
        id: 'audit-logs',
        title: 'Audit Logs',
        icon: 'fas fa-clipboard-list',
        path: 'pages/audit_logs.html',
        permission: ['admin', 'manager']
    }
];

async function loadSidebar() {
    try {
        const response = await fetch('../components/sidebar.html');
        const sidebarContent = await response.text();
        const appContainer = document.querySelector('.app-container');
        
        if (appContainer) {
            appContainer.insertAdjacentHTML('afterbegin', sidebarContent);
            
            // Mark current page as active
            const currentPage = window.location.pathname.split('/').pop();
            const navItems = document.querySelectorAll('.nav-item, .mobile-nav-item');
            navItems.forEach(item => {
                if (item.getAttribute('href').includes(currentPage)) {
                    item.classList.add('active');
                }
            });
            
            // Load user info and apply role-based access control
            await loadUserInfo();
            console.log('About to apply role-based access...');
            try {
                await applyRoleBasedAccess();
                console.log('Role-based access applied successfully');
            } catch (error) {
                console.error('ERROR in applyRoleBasedAccess:', error);
            }
            await updateLowStockIndicator();

            // Setup mobile menu - MUST BE AFTER DOM IS LOADED
            setupMobileMenu();

            // Setup sign out buttons
            setupSignOutButtons();

            // Start syncing user info
            syncUserInfo();
            setInterval(syncUserInfo, 1000);

            console.log('Sidebar loaded successfully');
            
            // Trigger mobile responsive initialization after sidebar is loaded
            if (window.mobileResponsive) {
                window.mobileResponsive.init();
            }
        }
    } catch (error) {
        console.error('Error loading sidebar:', error);
    }
}

async function loadUserInfo() {
    try {
        const { data: { user }, error: authError } = await supabaseClient.auth.getUser();
        
        if (authError) throw authError;
        if (!user) {
            console.warn('No authenticated user found');
            return;
        }

        const { data: userData, error: dbError } = await supabaseClient
            .from('users')
            .select('first_name, last_name, email, role')
            .eq('user_id', user.id)
            .single();

        if (dbError) {
            console.error('Error fetching user data:', dbError);
            updateUserDisplay(null, user.email);
            return;
        }
        updateUserDisplay(userData, user.email);
        
        // Store user role for access control
        window.currentUserRole = userData?.role || 'staff';

    } catch (error) {
        console.error('Error loading user info:', error);
    }
}

async function applyRoleBasedAccess() {
    try {
        console.log('applyRoleBasedAccess: STARTING');
        
        // Wait for user role to be loaded
        let attempts = 0;
        while (!window.currentUserRole && attempts < 20) {
            await new Promise(resolve => setTimeout(resolve, 100));
            attempts++;
        }
        
        const userRole = window.currentUserRole || 'staff';
        console.log('=== ROLE-BASED ACCESS CONTROL ===');
        console.log('Current User Role:', userRole);
        console.log('window.currentUserRole:', window.currentUserRole);
        console.log('Attempts to load role:', attempts);
    
    // Apply to both desktop and mobile nav items
    const navItems = document.querySelectorAll('.nav-item[data-permission], .mobile-nav-item[data-permission]');
    console.log('Found nav items:', navItems.length);
    
    navItems.forEach((item, index) => {
        const permissionAttr = item.getAttribute('data-permission');
        console.log(`Item ${index}:`, {
            text: item.textContent.trim(),
            permissionAttr: permissionAttr,
            href: item.getAttribute('href')
        });
        
        if (!permissionAttr) {
            console.log(`  -> No permission attribute, keeping visible`);
            return;
        }
        
        const allowedRoles = permissionAttr.split(',').map(role => role.trim());
        const isAllowed = allowedRoles.includes(userRole);
        
        console.log(`  -> Allowed roles: [${allowedRoles.join(', ')}]`);
        console.log(`  -> Is allowed: ${isAllowed}`);
        
        if (!isAllowed) {
            // Multiple methods to ensure hiding
            item.style.setProperty('display', 'none', 'important');
            item.style.setProperty('visibility', 'hidden', 'important');
            item.style.setProperty('height', '0', 'important');
            item.style.setProperty('overflow', 'hidden', 'important');
            item.style.setProperty('margin', '0', 'important');
            item.style.setProperty('padding', '0', 'important');
            item.style.setProperty('opacity', '0', 'important');
            item.style.setProperty('pointer-events', 'none', 'important');
            item.classList.add('role-hidden');
            item.remove(); // Actually remove from DOM
            console.log(`  -> HIDING and REMOVING this item`);
        } else {
            console.log(`  -> Keeping visible`);
        }
    });
    
    // Hide empty section headers (desktop)
    const sidebarSections = document.querySelectorAll('.sidebar-section');
    sidebarSections.forEach(section => {
        const visibleItems = Array.from(section.querySelectorAll('.nav-item')).filter(item => {
            return item.style.display !== 'none';
        });
        
        if (visibleItems.length === 0) {
            section.style.display = 'none';
        }
    });

    // Hide empty mobile sections
    const mobileSections = document.querySelectorAll('.mobile-nav-section');
    mobileSections.forEach(section => {
        const visibleItems = Array.from(section.querySelectorAll('.mobile-nav-item')).filter(item => {
            return item.style.display !== 'none';
        });
        
        if (visibleItems.length === 0) {
            section.style.display = 'none';
        }
    });
    
    console.log('=== ROLE-BASED ACCESS CONTROL COMPLETE ===');
    
    } catch (error) {
        console.error('ERROR in applyRoleBasedAccess:', error);
        throw error;
    }
}

async function checkLowStockItems() {
    try {
        const { data: lowStockItems } = await supabaseClient
            .from('inventory_stock')
            .select('quantity') 
            .lt('quantity', 10)
            .gt('quantity', 0);

        return lowStockItems && lowStockItems.length > 0;
    } catch (error) {
        console.error('Error checking low stock items:', error);
        return false;
    }
}

async function checkOutOfStockItems() {
    try {
        const { data: outOfStockItems } = await supabaseClient
            .from('inventory_stock')
            .select('quantity')
            .eq('quantity', 0);

        return outOfStockItems && outOfStockItems.length > 0;
    } catch (error) {
        console.error('Error checking out of stock items:', error);
        return false;
    }
}

async function updateLowStockIndicator() {
    try {
        const hasLowStock = await checkLowStockItems();
        const hasOutOfStock = await checkOutOfStockItems();
        const dashboardNavItem = document.querySelector('a[href="../pages/dashboard.html"]');
        const indicatorDot = dashboardNavItem ? dashboardNavItem.querySelector('.indicator-dot') : null;

        if (indicatorDot) {
            if (hasOutOfStock) {
                indicatorDot.style.display = 'block';
                indicatorDot.classList.add('flashing');
                indicatorDot.classList.remove('low-stock');
            } else if (hasLowStock) {
                indicatorDot.style.display = 'block';
                indicatorDot.classList.add('low-stock');
                indicatorDot.classList.remove('flashing');
            } else {
                indicatorDot.style.display = 'none';
                indicatorDot.classList.remove('low-stock', 'flashing');
            }
        }
    } catch (error) {
        console.error('Error updating low stock indicator:', error);
    }
}

function updateUserDisplay(userData, fallbackEmail) {
    // Update both desktop and mobile user displays
    const userNameElements = document.querySelectorAll('.user-name, .mobile-user-name');
    const userRoleElements = document.querySelectorAll('.user-role, .mobile-user-role');

    if (userData && userData.first_name && userData.last_name) {
        userNameElements.forEach(element => {
            if (element) {
                element.textContent = `${userData.first_name} ${userData.last_name}`;
            }
        });
        userRoleElements.forEach(element => {
            if (element) {
                const roleText = userData.role ? userData.role.charAt(0).toUpperCase() + userData.role.slice(1) : 'User';
                element.textContent = roleText;
            }
        });
    } else {    
        userNameElements.forEach(element => {
            if (element) {
                element.textContent = fallbackEmail || 'Guest';
            }
        });
        userRoleElements.forEach(element => {
            if (element) {
                element.textContent = '';
            }
        });
    }
}

// Setup mobile menu functionality
function setupMobileMenu() {
    const mobileMenuToggle = document.getElementById('mobile-menu-toggle');
    const mobileNavDropdown = document.getElementById('mobile-nav-dropdown');
    const mobileNavItems = document.querySelectorAll('.mobile-nav-item');

    if (!mobileMenuToggle || !mobileNavDropdown) {
        console.error('Mobile menu elements not found');
        return;
    }

    // Toggle mobile menu
    mobileMenuToggle.addEventListener('click', function(e) {
        e.stopPropagation();
        mobileNavDropdown.classList.toggle('open');
        
        // Change icon
        const icon = this.querySelector('i');
        if (mobileNavDropdown.classList.contains('open')) {
            icon.classList.remove('fa-bars');
            icon.classList.add('fa-times');
        } else {
            icon.classList.remove('fa-times');
            icon.classList.add('fa-bars');
        }
    });

    // Close menu when clicking on a nav item
    mobileNavItems.forEach(item => {
        item.addEventListener('click', function() {
            if (mobileNavDropdown) {
                mobileNavDropdown.classList.remove('open');
                const icon = mobileMenuToggle?.querySelector('i');
                if (icon) {
                    icon.classList.remove('fa-times');
                    icon.classList.add('fa-bars');
                }
            }
        });
    });

    // Close menu when clicking outside
    document.addEventListener('click', function(event) {
        if (mobileNavDropdown && mobileMenuToggle) {
            const isClickInside = mobileNavDropdown.contains(event.target) || 
                                mobileMenuToggle.contains(event.target);
            
            if (!isClickInside && mobileNavDropdown.classList.contains('open')) {
                mobileNavDropdown.classList.remove('open');
                const icon = mobileMenuToggle.querySelector('i');
                if (icon) {
                    icon.classList.remove('fa-times');
                    icon.classList.add('fa-bars');
                }
            }
        }
    });
}

// Setup sign out functionality for both desktop and mobile
function setupSignOutButtons() {
    const signOutBtns = document.querySelectorAll('.sign-out-btn, .mobile-sign-out-btn');
    
    signOutBtns.forEach(btn => {
        btn.addEventListener('click', async (e) => {
            e.preventDefault();
            
            // Confirm logout
            const confirmLogout = confirm('Are you sure you want to sign out?');
            if (!confirmLogout) {
                return;
            }
            
            try {
                // Change button text to show loading
                const originalHTML = btn.innerHTML;
                btn.innerHTML = '<i class="fas fa-spinner fa-spin"></i><span>Signing out...</span>';
                btn.style.pointerEvents = 'none';
                
                const { error } = await supabaseClient.auth.signOut();
                if (error) throw error;
                
                // Show success message and wait before redirect
                if (window.utils && window.utils.showToast) {
                    window.utils.showToast('Signing out...', 'success');
                    setTimeout(() => {
                        window.location.href = '../pages/auth.html?logged_out=true';
                    }, 1000);
                } else {
                    alert('✅ You have been signed out successfully');
                    window.location.href = '../pages/auth.html?logged_out=true';
                }
                
            } catch (error) {
                console.error('Error signing out:', error);
                btn.innerHTML = originalHTML;
                btn.style.pointerEvents = 'auto';
                
                if (window.utils && window.utils.showToast) {
                    window.utils.showToast('Error signing out: ' + error.message, 'error');
                } else {
                    alert('❌ Error signing out: ' + error.message);
                }
            }
        });
    });
}

// Sync user info between desktop and mobile
function syncUserInfo() {
    const desktopUserName = document.querySelector('.sidebar .user-name');
    const desktopUserRole = document.querySelector('.sidebar .user-role');
    const mobileUserName = document.querySelector('.mobile-user-name');
    const mobileUserRole = document.querySelector('.mobile-user-role');

    if (desktopUserName && mobileUserName) {
        mobileUserName.textContent = desktopUserName.textContent;
    }
    if (desktopUserRole && mobileUserRole) {
        mobileUserRole.textContent = desktopUserRole.textContent;
    }
}

// Initialize sidebar on page load
document.addEventListener('DOMContentLoaded', loadSidebar);
