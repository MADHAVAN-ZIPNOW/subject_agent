const messages = { denied: 'This account is not allowed here.', failed: 'Sign-in did not finish. Please try again.', setup: 'Sign-in is not set up on the server yet.' };
document.querySelector('#error').textContent = messages[new URLSearchParams(location.search).get('error')] || '';
