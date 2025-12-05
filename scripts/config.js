const SUPABASE_URL = 'https://wxhkhxsxftundtrahpst.supabase.co';
const SUPABASE_ANON_KEY = 'sb_publishable_4rGJ415IEeVrkNwwyr2EMg_y1u-QpRl';

const supabaseClient = window.supabase.createClient(SUPABASE_URL, SUPABASE_ANON_KEY);

// Auth helper functions
async function checkAuth() {
    const { data: { session } } = await supabaseClient.auth.getSession();
    return session;
}

async function requireAuth() {
    const session = await checkAuth();
    if (!session) {
        window.location.href = '/pages/auth.html';
        return null;
    }
    return session;
}

async function getCurrentUser() {
    const { data: { user } } = await supabaseClient.auth.getUser();
    return user;
}

async function signOut() {
    const { error } = await supabaseClient.auth.signOut();
    if (!error) {
        window.location.href = '/pages/auth.html';
    }
    return error;
}

// Set up sign out button listener
document.addEventListener('DOMContentLoaded', () => {
    const signOutBtn = document.querySelector('.sign-out-btn');
    if (signOutBtn) {
        signOutBtn.addEventListener('click', async (e) => {
            e.preventDefault();
            await signOut();
        });
    }
});

// Export to global scope
window.supabaseClient = supabaseClient;
window.authHelpers = {
    checkAuth,
    requireAuth,
    getCurrentUser,
    signOut
};