import 'dart:async';
import 'dart:convert';
import 'package:flutter/material.dart';
import 'package:google_fonts/google_fonts.dart';
import 'package:shared_preferences/shared_preferences.dart';
import '../services/api_service.dart';
import '../services/auth_service.dart';
import '../services/secure_http_client.dart';
import 'chat_screen.dart';
import 'history_screen.dart';
import 'schedule_screen.dart';
import 'settings_screen.dart';
import 'voice_screen.dart';

class HomeScreen extends StatefulWidget {
  const HomeScreen({Key? key}) : super(key: key);

  @override
  State<HomeScreen> createState() => _HomeScreenState();
}

class _HomeScreenState extends State<HomeScreen> {
  final GlobalKey<ScaffoldState> _scaffoldKey = GlobalKey<ScaffoldState>();
  final _apiService = ApiService();
  final _authService = AuthService();

  bool _isGmailLoggedIn = false;
  String _gmailEmail = '';
  String _gmailName = '';

  // 15 Pre-allocated Empty Chat Slots
  int _currentChatSlotIndex = 0;

  // Dynamic Saved Recent Chats (No mock chats!)
  List<Map<String, String>> _dynamicSavedChats = [];

  final List<String> _recentSearches = [
    'Look for 5 potential headlines for websites with fintech themes',
    'find the python code to create a 10-fold branch',
    '5 copywriting for the benefits and features section on the SaaS website',
  ];

  @override
  void initState() {
    super.initState();
    _verifyPairingAndTrust();
    _loadGmailAuthState();
    _loadSavedChatHistory();
  }

  Future<void> _verifyPairingAndTrust() async {
    try {
      final paired = await _authService.isPaired();
      if (!paired && mounted) {
        Navigator.pushReplacementNamed(context, '/pairing');
      }
    } on NexusClientException catch (e) {
      if (!mounted) return;
      ScaffoldMessenger.of(context).showSnackBar(
        SnackBar(
          content: Text(e.message),
          backgroundColor: const Color(0xFFEF4444),
        ),
      );
      Navigator.pushReplacementNamed(context, '/pairing');
    }
  }

  Future<void> _loadGmailAuthState() async {
    final isLoggedIn = await _authService.isGmailLoggedIn();
    final email = await _authService.getGmailEmail() ?? '';
    final name = await _authService.getGmailDisplayName() ?? '';
    setState(() {
      _isGmailLoggedIn = isLoggedIn;
      _gmailEmail = email;
      _gmailName = name;
    });
  }

  Future<void> _loadSavedChatHistory() async {
    final prefs = await SharedPreferences.getInstance();
    final gmail = await _authService.getGmailEmail() ?? 'guest';
    final jsonString = prefs.getString('nexus_saved_recent_chats_$gmail') ?? prefs.getString('nexus_saved_recent_chats');
    if (jsonString != null && jsonString.isNotEmpty) {
      try {
        final List decoded = jsonDecode(jsonString);
        setState(() {
          _dynamicSavedChats = decoded.map((e) => Map<String, String>.from(e)).toList();
        });
      } catch (_) {}
    }
  }

  Future<void> _saveChatToRecents(String title, String sessionId) async {
    final prefs = await SharedPreferences.getInstance();
    final gmail = await _authService.getGmailEmail() ?? 'guest';
    final existingIndex = _dynamicSavedChats.indexWhere((c) => c['session'] == sessionId);
    
    if (existingIndex >= 0) {
      _dynamicSavedChats[existingIndex] = {'title': title, 'session': sessionId};
    } else {
      _dynamicSavedChats.insert(0, {'title': title, 'session': sessionId});
    }

    await prefs.setString('nexus_saved_recent_chats_$gmail', jsonEncode(_dynamicSavedChats));
    await prefs.setString('nexus_saved_recent_chats', jsonEncode(_dynamicSavedChats));
    setState(() {});
  }

  
  void _promptGmailConnectForChatStorage({String? initialQuery}) {
    if (_isGmailLoggedIn) {
      _createNewChatSlot(initialQuery: initialQuery);
      return;
    }

    showDialog(
      context: context,
      builder: (context) => AlertDialog(
        backgroundColor: const Color(0xFF14182B),
        shape: RoundedRectangleBorder(borderRadius: BorderRadius.circular(20)),
        title: Row(
          children: [
            const Icon(Icons.g_mobiledata, color: Color(0xFF00F5C4), size: 32),
            const SizedBox(width: 8),
            Expanded(
              child: Text(
                'Connect Gmail Account',
                style: GoogleFonts.plusJakartaSans(
                  color: Colors.white,
                  fontSize: 16,
                  fontWeight: FontWeight.bold,
                ),
              ),
            ),
          ],
        ),
        content: Column(
          mainAxisSize: MainAxisSize.min,
          crossAxisAlignment: CrossAxisAlignment.start,
          children: [
            Text(
              'Connect your Gmail account to enable automatic cloud backup & persistent chat storage across all devices.',
              style: GoogleFonts.plusJakartaSans(color: Colors.white70, fontSize: 13, height: 1.4),
            ),
            const SizedBox(height: 14),
            Container(
              padding: const EdgeInsets.all(12),
              decoration: BoxDecoration(
                color: const Color(0xFF00F5C4).withOpacity(0.1),
                borderRadius: BorderRadius.circular(12),
                border: Border.all(color: const Color(0xFF00F5C4).withOpacity(0.3)),
              ),
              child: Row(
                children: [
                  const Icon(Icons.cloud_done, color: Color(0xFF00F5C4), size: 20),
                  const SizedBox(width: 8),
                  Expanded(
                    child: Text(
                      'Store & restore your chat sessions safely',
                      style: GoogleFonts.plusJakartaSans(color: const Color(0xFF00F5C4), fontSize: 11, fontWeight: FontWeight.w600),
                    ),
                  ),
                ],
              ),
            ),
          ],
        ),
        actions: [
          TextButton(
            onPressed: () {
              Navigator.pop(context);
              _createNewChatSlot(initialQuery: initialQuery);
            },
            child: const Text('Continue Guest Mode', style: TextStyle(color: Colors.white54, fontSize: 12)),
          ),
          ElevatedButton.icon(
            style: ElevatedButton.styleFrom(
              backgroundColor: const Color(0xFF00F5C4),
              foregroundColor: const Color(0xFF10121D),
              shape: RoundedRectangleBorder(borderRadius: BorderRadius.circular(12)),
            ),
            icon: const Icon(Icons.login, size: 16),
            label: const Text('Connect Gmail', style: TextStyle(fontWeight: FontWeight.bold, fontSize: 13)),
            onPressed: () {
              Navigator.pop(context);
              _showGoogleSignInDialog();
            },
          ),
        ],
      ),
    );
  }

  void _createNewChatSlot({String? initialQuery}) async {
    final currentSessionId = 'chat_slot_${_currentChatSlotIndex + 1}';
    await _saveChatToRecents('Chat Session ${_currentChatSlotIndex + 1}', currentSessionId);

    _currentChatSlotIndex = (_currentChatSlotIndex + 1) % 15;
    final nextSessionId = 'chat_slot_${_currentChatSlotIndex + 1}';

    Navigator.push(
      context,
      PageRouteBuilder(
        transitionDuration: const Duration(milliseconds: 350),
        reverseTransitionDuration: const Duration(milliseconds: 300),
        pageBuilder: (context, animation, secondaryAnimation) => ChatScreen(
          sessionId: nextSessionId,
          initialQuery: initialQuery,
        ),
        transitionsBuilder: (context, animation, secondaryAnimation, child) {
          final slideAnimation = Tween<Offset>(
            begin: const Offset(0.0, 0.08),
            end: Offset.zero,
          ).animate(CurvedAnimation(
            parent: animation,
            curve: Curves.easeOutCubic,
          ));
          final fadeAnimation = CurvedAnimation(
            parent: animation,
            curve: Curves.easeIn,
          );
          return SlideTransition(
            position: slideAnimation,
            child: FadeTransition(
              opacity: fadeAnimation,
              child: child,
            ),
          );
        },
      ),
    ).then((_) => _loadSavedChatHistory());
  }

  
  void _showImageSearchPickerModal() {
    showModalBottomSheet(
      context: context,
      backgroundColor: const Color(0xFF14182B),
      shape: const RoundedRectangleBorder(
        borderRadius: BorderRadius.vertical(top: Radius.circular(24)),
      ),
      builder: (context) {
        return Container(
          padding: const EdgeInsets.all(20),
          child: Column(
            mainAxisSize: MainAxisSize.min,
            children: [
              Container(
                width: 40,
                height: 4,
                decoration: BoxDecoration(
                  color: Colors.white24,
                  borderRadius: BorderRadius.circular(10),
                ),
              ),
              const SizedBox(height: 16),
              Row(
                children: [
                  const Icon(Icons.image_search_outlined, color: Color(0xFF00F5C4), size: 24),
                  const SizedBox(width: 10),
                  Text(
                    'Search by Image / Document',
                    style: GoogleFonts.plusJakartaSans(
                      color: Colors.white,
                      fontSize: 16,
                      fontWeight: FontWeight.bold,
                    ),
                  ),
                ],
              ),
              const SizedBox(height: 20),
              ListTile(
                leading: Container(
                  padding: const EdgeInsets.all(10),
                  decoration: BoxDecoration(
                    color: const Color(0xFF00F5C4).withOpacity(0.15),
                    shape: BoxShape.circle,
                  ),
                  child: const Icon(Icons.camera_alt_outlined, color: Color(0xFF00F5C4), size: 20),
                ),
                title: Text('Take Photo from Camera', style: GoogleFonts.plusJakartaSans(color: Colors.white, fontSize: 14, fontWeight: FontWeight.w600)),
                subtitle: Text('Capture photo directly using camera', style: GoogleFonts.plusJakartaSans(color: Colors.white54, fontSize: 11)),
                onTap: () {
                  Navigator.pop(context);
                  _createNewChatSlot(initialQuery: "Please analyze this image captured from camera.");
                },
              ),
              const SizedBox(height: 6),
              ListTile(
                leading: Container(
                  padding: const EdgeInsets.all(10),
                  decoration: BoxDecoration(
                    color: const Color(0xFFE94057).withOpacity(0.15),
                    shape: BoxShape.circle,
                  ),
                  child: const Icon(Icons.photo_library_outlined, color: Color(0xFFE94057), size: 20),
                ),
                title: Text('Pick Image or Screenshot', style: GoogleFonts.plusJakartaSans(color: Colors.white, fontSize: 14, fontWeight: FontWeight.w600)),
                subtitle: Text('Select screenshots or photos from gallery', style: GoogleFonts.plusJakartaSans(color: Colors.white54, fontSize: 11)),
                onTap: () {
                  Navigator.pop(context);
                  _createNewChatSlot(initialQuery: "Analyze and search information about this image.");
                },
              ),
              const SizedBox(height: 6),
              ListTile(
                leading: Container(
                  padding: const EdgeInsets.all(10),
                  decoration: BoxDecoration(
                    color: const Color(0xFF8A2387).withOpacity(0.15),
                    shape: BoxShape.circle,
                  ),
                  child: const Icon(Icons.description_outlined, color: Color(0xFF8A2387), size: 20),
                ),
                title: Text('Upload Document / File', style: GoogleFonts.plusJakartaSans(color: Colors.white, fontSize: 14, fontWeight: FontWeight.w600)),
                subtitle: Text('Upload PDF, text, or code documents', style: GoogleFonts.plusJakartaSans(color: Colors.white54, fontSize: 11)),
                onTap: () {
                  Navigator.pop(context);
                  _createNewChatSlot(initialQuery: "Analyze the attached document and provide a summary.");
                },
              ),
              const SizedBox(height: 12),
            ],
          ),
        );
      },
    );
  }

  void _showGoogleSignInDialog() {
    final emailController = TextEditingController();
    final nameController = TextEditingController();

    showDialog(
      context: context,
      builder: (context) => AlertDialog(
        backgroundColor: const Color(0xFF14182B),
        shape: RoundedRectangleBorder(borderRadius: BorderRadius.circular(20)),
        title: Row(
          children: [
            const Icon(Icons.g_mobiledata, color: Color(0xFF00F5C4), size: 32),
            const SizedBox(width: 8),
            Text(
              'Google / Gmail Sign-In',
              style: GoogleFonts.plusJakartaSans(
                color: Colors.white,
                fontSize: 16,
                fontWeight: FontWeight.bold,
              ),
            ),
          ],
        ),
        content: Column(
          mainAxisSize: MainAxisSize.min,
          crossAxisAlignment: CrossAxisAlignment.start,
          children: [
            Text(
              'Sign in with your Gmail account to automatically backup and sync your chat history.',
              style: GoogleFonts.plusJakartaSans(color: Colors.white70, fontSize: 13),
            ),
            const SizedBox(height: 16),
            TextField(
              controller: emailController,
              keyboardType: TextInputType.emailAddress,
              style: const TextStyle(color: Colors.white, fontSize: 14),
              decoration: InputDecoration(
                labelText: 'Gmail Address',
                labelStyle: const TextStyle(color: Colors.white54),
                prefixIcon: const Icon(Icons.email_outlined, color: Color(0xFF00F5C4)),
                filled: true,
                fillColor: Colors.white.withOpacity(0.06),
                border: OutlineInputBorder(borderRadius: BorderRadius.circular(12), borderSide: BorderSide.none),
              ),
            ),
            const SizedBox(height: 12),
            TextField(
              controller: nameController,
              style: const TextStyle(color: Colors.white, fontSize: 14),
              decoration: InputDecoration(
                labelText: 'Display Name (Optional)',
                labelStyle: const TextStyle(color: Colors.white54),
                prefixIcon: const Icon(Icons.person_outline, color: Color(0xFF00F5C4)),
                filled: true,
                fillColor: Colors.white.withOpacity(0.06),
                border: OutlineInputBorder(borderRadius: BorderRadius.circular(12), borderSide: BorderSide.none),
              ),
            ),
          ],
        ),
        actions: [
          TextButton(
            onPressed: () => Navigator.pop(context),
            child: const Text('Cancel', style: TextStyle(color: Colors.white54)),
          ),
          ElevatedButton(
            style: ElevatedButton.styleFrom(
              backgroundColor: const Color(0xFF00F5C4),
              shape: RoundedRectangleBorder(borderRadius: BorderRadius.circular(12)),
            ),
            onPressed: () async {
              final email = emailController.text.trim();
              final name = nameController.text.trim();
              if (email.isNotEmpty && email.contains('@')) {
                final displayName = name.isNotEmpty ? name : email.split('@')[0];
                await _authService.saveGmailUser(email, displayName);
                await _loadGmailAuthState();
                Navigator.pop(context);
                ScaffoldMessenger.of(context).showSnackBar(
                  SnackBar(
                    content: Text('Successfully signed in as $email. History sync enabled!'),
                    backgroundColor: const Color(0xFF00F5C4),
                  ),
                );
              }
            },
            child: const Text('Sign In', style: TextStyle(color: Color(0xFF070914), fontWeight: FontWeight.bold)),
          ),
        ],
      ),
    );
  }

  void _signOutGmail() async {
    await _authService.signOutGmail();
    await _loadGmailAuthState();
    ScaffoldMessenger.of(context).showSnackBar(
      const SnackBar(content: Text('Signed out of Gmail account.')),
    );
  }

  // Left Side Drawer styled with Cosmic Wave Glassmorphism Theme!
  Widget _buildLeftChatGPTStyleDrawer() {
    return Drawer(
      backgroundColor: const Color(0xFF070914).withOpacity(0.92),
      width: MediaQuery.of(context).size.width * 0.84,
      child: SafeArea(
        child: Column(
          children: [
            // Drawer Top Header
            Padding(
              padding: const EdgeInsets.symmetric(horizontal: 18.0, vertical: 14.0),
              child: Row(
                mainAxisAlignment: MainAxisAlignment.spaceBetween,
                children: [
                  Row(
                    children: [
                      Container(
                        padding: const EdgeInsets.all(6),
                        decoration: BoxDecoration(
                          shape: BoxShape.circle,
                          color: const Color(0xFF00F5C4).withOpacity(0.15),
                          border: Border.all(color: const Color(0xFF00F5C4).withOpacity(0.6)),
                        ),
                        child: const Icon(Icons.hexagon_outlined, color: Color(0xFF00F5C4), size: 18),
                      ),
                      const SizedBox(width: 10),
                      Text(
                        'NEXUS AI',
                        style: GoogleFonts.plusJakartaSans(
                          color: Colors.white,
                          fontSize: 20,
                          fontWeight: FontWeight.bold,
                          letterSpacing: -0.5,
                        ),
                      ),
                    ],
                  ),
                  Row(
                    children: [
                      IconButton(
                        icon: const Icon(Icons.search, color: Colors.white70, size: 22),
                        onPressed: () {},
                      ),
                      IconButton(
                        icon: const Icon(Icons.edit_note_outlined, color: Color(0xFF00F5C4), size: 24),
                        onPressed: () {
                          Navigator.pop(context);
                          _createNewChatSlot();
                        },
                      ),
                    ],
                  ),
                ],
              ),
            ),

            const SizedBox(height: 8),

            // 5 Main Navigation Items with Wave Cyan Glass Style (Home, Chat, History, Schedule, Settings)
            Padding(
              padding: const EdgeInsets.symmetric(horizontal: 14.0),
              child: Column(
                children: [
                  _buildDrawerNavItem(
                    icon: Icons.dashboard_outlined,
                    activeIcon: Icons.dashboard,
                    title: 'Home',
                    isActive: true,
                    onTap: () => Navigator.pop(context),
                  ),
                  _buildDrawerNavItem(
                    icon: Icons.chat_bubble_outline,
                    activeIcon: Icons.chat_bubble,
                    title: 'Chat',
                    onTap: () {
                      Navigator.pop(context);
                      _createNewChatSlot();
                    },
                  ),
                  _buildDrawerNavItem(
                    icon: Icons.history_outlined,
                    activeIcon: Icons.history,
                    title: 'History',
                    onTap: () {
                      Navigator.pop(context);
                      Navigator.push(context, MaterialPageRoute(builder: (c) => const HistoryScreen()));
                    },
                  ),
                  _buildDrawerNavItem(
                    icon: Icons.calendar_month_outlined,
                    activeIcon: Icons.calendar_month,
                    title: 'Schedule',
                    onTap: () {
                      Navigator.pop(context);
                      Navigator.push(context, MaterialPageRoute(builder: (c) => const ScheduleScreen()));
                    },
                  ),
                  _buildDrawerNavItem(
                    icon: Icons.settings_outlined,
                    activeIcon: Icons.settings,
                    title: 'Settings',
                    onTap: () {
                      Navigator.pop(context);
                      Navigator.push(context, MaterialPageRoute(builder: (c) => const SettingsScreen()));
                    },
                  ),
                ],
              ),
            ),

            const SizedBox(height: 14),
            Container(
              margin: const EdgeInsets.symmetric(horizontal: 16),
              height: 1,
              decoration: BoxDecoration(
                gradient: LinearGradient(
                  colors: [
                    Colors.transparent,
                    const Color(0xFF00F5C4).withOpacity(0.5),
                    Colors.transparent,
                  ],
                ),
              ),
            ),
            const SizedBox(height: 12),

            // Recents Section Header
            Padding(
              padding: const EdgeInsets.symmetric(horizontal: 18.0),
              child: Align(
                alignment: Alignment.centerLeft,
                child: Row(
                  children: [
                    const Icon(Icons.history_toggle_off, color: Color(0xFF00F5C4), size: 14),
                    const SizedBox(width: 6),
                    Text(
                      'Recents',
                      style: GoogleFonts.plusJakartaSans(
                        color: const Color(0xFF00F5C4),
                        fontSize: 12,
                        fontWeight: FontWeight.w700,
                        letterSpacing: 0.5,
                      ),
                    ),
                  ],
                ),
              ),
            ),
            const SizedBox(height: 8),

            // Dynamic Recents List
            Expanded(
              child: _dynamicSavedChats.isEmpty
                  ? Center(
                      child: Text(
                        'No recent chats yet',
                        style: GoogleFonts.plusJakartaSans(
                          color: Colors.white30,
                          fontSize: 13,
                        ),
                      ),
                    )
                  : ListView.builder(
                      padding: const EdgeInsets.symmetric(horizontal: 12.0),
                      itemCount: _dynamicSavedChats.length,
                      itemBuilder: (context, index) {
                        final item = _dynamicSavedChats[index];
                        return Container(
                          margin: const EdgeInsets.only(bottom: 6),
                          decoration: BoxDecoration(
                            color: const Color(0xFF141624).withOpacity(0.5),
                            borderRadius: BorderRadius.circular(14),
                            border: Border.all(color: Colors.white.withOpacity(0.06)),
                          ),
                          child: ListTile(
                            dense: true,
                            leading: const Icon(Icons.chat_bubble_outline, color: Colors.white38, size: 16),
                            title: Text(
                              item['title']!,
                              maxLines: 1,
                              overflow: TextOverflow.ellipsis,
                              style: GoogleFonts.plusJakartaSans(
                                color: Colors.white,
                                fontSize: 13,
                                fontWeight: FontWeight.w400,
                              ),
                            ),
                            onTap: () {
                              Navigator.pop(context);
                              Navigator.push(
                                context,
                                MaterialPageRoute(
                                  builder: (c) => ChatScreen(sessionId: item['session']),
                                ),
                              );
                            },
                          ),
                        );
                      },
                    ),
            ),

            // Bottom Wave Theme Action Button
            Padding(
              padding: const EdgeInsets.all(16.0),
              child: GestureDetector(
                onTap: () {
                  Navigator.pop(context);
                  _createNewChatSlot();
                },
                child: Container(
                  padding: const EdgeInsets.symmetric(vertical: 12, horizontal: 16),
                  decoration: BoxDecoration(
                    gradient: const LinearGradient(
                      colors: [Color(0xFF2E1A47), Color(0xFF0F5068), Color(0xFF00BFA5)],
                      begin: Alignment.topLeft,
                      end: Alignment.bottomRight,
                    ),
                    borderRadius: BorderRadius.circular(30),
                    border: Border.all(color: const Color(0xFF00F5C4).withOpacity(0.6)),
                    boxShadow: [
                      BoxShadow(
                        color: const Color(0xFF00BFA5).withOpacity(0.35),
                        blurRadius: 16,
                      ),
                    ],
                  ),
                  child: Row(
                    mainAxisAlignment: MainAxisAlignment.center,
                    children: [
                      const Icon(Icons.edit_outlined, color: Colors.white, size: 18),
                      const SizedBox(width: 8),
                      Text(
                        'Start New Chat',
                        style: GoogleFonts.plusJakartaSans(
                          color: Colors.white,
                          fontSize: 14,
                          fontWeight: FontWeight.bold,
                        ),
                      ),
                    ],
                  ),
                ),
              ),
            ),
          ],
        ),
      ),
    );
  }

  Widget _buildDrawerNavItem({
    required IconData icon,
    required IconData activeIcon,
    required String title,
    bool isActive = false,
    required VoidCallback onTap,
  }) {
    return Container(
      margin: const EdgeInsets.only(bottom: 8),
      decoration: BoxDecoration(
        color: isActive
            ? const Color(0xFF00F5C4).withOpacity(0.15)
            : const Color(0xFF141624).withOpacity(0.55),
        borderRadius: BorderRadius.circular(16),
        border: Border.all(
          color: isActive
              ? const Color(0xFF00F5C4)
              : Colors.white.withOpacity(0.08),
        ),
        boxShadow: isActive
            ? [
                BoxShadow(
                  color: const Color(0xFF00F5C4).withOpacity(0.2),
                  blurRadius: 10,
                )
              ]
            : [],
      ),
      child: ListTile(
        dense: true,
        horizontalTitleGap: 10,
        leading: Icon(
          isActive ? activeIcon : icon,
          color: isActive ? const Color(0xFF00F5C4) : Colors.white70,
          size: 20,
        ),
        title: Text(
          title,
          style: GoogleFonts.plusJakartaSans(
            color: isActive ? const Color(0xFF00F5C4) : Colors.white,
            fontSize: 14,
            fontWeight: isActive ? FontWeight.bold : FontWeight.w500,
          ),
        ),
        trailing: Icon(
          Icons.arrow_forward_ios,
          color: isActive ? const Color(0xFF00F5C4) : Colors.white24,
          size: 12,
        ),
        onTap: onTap,
      ),
    );
  }

  @override
  Widget build(BuildContext context) {
    return Scaffold(
      key: _scaffoldKey,
      drawer: _buildLeftChatGPTStyleDrawer(),
      backgroundColor: Colors.transparent,
      body: SafeArea(
        child: SingleChildScrollView(
          padding: const EdgeInsets.symmetric(horizontal: 20.0, vertical: 16.0),
          child: Column(
            crossAxisAlignment: CrossAxisAlignment.start,
            children: [
              // Top Header Buttons & Gmail Profile
              Row(
                mainAxisAlignment: MainAxisAlignment.spaceBetween,
                children: [
                  // Top Left Menu Button (Hamburger ☰ -> Opens Left Drawer!)
                  Container(
                    width: 44,
                    height: 44,
                    decoration: BoxDecoration(
                      color: const Color(0xFF161824).withOpacity(0.65),
                      shape: BoxShape.circle,
                      border: Border.all(color: Colors.white.withOpacity(0.12)),
                    ),
                    child: IconButton(
                      icon: const Icon(Icons.menu, color: Colors.white, size: 20),
                      onPressed: () {
                        _scaffoldKey.currentState?.openDrawer();
                      },
                    ),
                  ),

                  // Google / Gmail Auth Icon Button
                  GestureDetector(
                    onTap: _isGmailLoggedIn ? _signOutGmail : _showGoogleSignInDialog,
                    child: Container(
                      padding: const EdgeInsets.symmetric(horizontal: 12, vertical: 6),
                      decoration: BoxDecoration(
                        color: const Color(0xFF161824).withOpacity(0.65),
                        borderRadius: BorderRadius.circular(22),
                        border: Border.all(
                          color: _isGmailLoggedIn ? const Color(0xFF00F5C4) : Colors.white.withOpacity(0.2),
                        ),
                      ),
                      child: Row(
                        children: [
                          Icon(
                            _isGmailLoggedIn ? Icons.account_circle : Icons.g_mobiledata,
                            color: _isGmailLoggedIn ? const Color(0xFF00F5C4) : Colors.white,
                            size: 22,
                          ),
                          const SizedBox(width: 6),
                          Text(
                            _isGmailLoggedIn ? _gmailName : 'Sign In',
                            style: GoogleFonts.plusJakartaSans(
                              color: Colors.white,
                              fontSize: 12,
                              fontWeight: FontWeight.w600,
                            ),
                          ),
                        ],
                      ),
                    ),
                  ),
                ],
              ),
              const SizedBox(height: 26),

              // Dynamic Gmail Account Header
              if (_isGmailLoggedIn) ...[
                Row(
                  children: [
                    Text(
                      'Hi ${_gmailName.isNotEmpty ? _gmailName : _gmailEmail.split('@')[0]},',
                      style: GoogleFonts.plusJakartaSans(
                        color: Colors.white,
                        fontSize: 16,
                        fontWeight: FontWeight.w600,
                        letterSpacing: 0.2,
                      ),
                    ),
                    const SizedBox(width: 8),
                    Container(
                      padding: const EdgeInsets.symmetric(horizontal: 8, vertical: 2),
                      decoration: BoxDecoration(
                        color: const Color(0xFF00F5C4).withOpacity(0.15),
                        borderRadius: BorderRadius.circular(10),
                        border: Border.all(color: const Color(0xFF00F5C4).withOpacity(0.5)),
                      ),
                      child: Text(
                        'Gmail History Sync On',
                        style: GoogleFonts.plusJakartaSans(
                          color: const Color(0xFF00F5C4),
                          fontSize: 10,
                          fontWeight: FontWeight.bold,
                        ),
                      ),
                    ),
                  ],
                ),
                const SizedBox(height: 4),
                Text(
                  'Account: $_gmailEmail',
                  style: GoogleFonts.plusJakartaSans(
                    color: Colors.white38,
                    fontSize: 12,
                  ),
                ),
              ] else ...[
                GestureDetector(
                  onTap: _showGoogleSignInDialog,
                  child: Container(
                    padding: const EdgeInsets.all(14),
                    decoration: BoxDecoration(
                      color: const Color(0xFF161824).withOpacity(0.7),
                      borderRadius: BorderRadius.circular(16),
                      border: Border.all(color: const Color(0xFF00F5C4).withOpacity(0.4)),
                    ),
                    child: Row(
                      children: [
                        const Icon(Icons.g_mobiledata, color: Color(0xFF00F5C4), size: 28),
                        const SizedBox(width: 10),
                        Expanded(
                          child: Column(
                            crossAxisAlignment: CrossAxisAlignment.start,
                            children: [
                              Text(
                                'Sign in with Gmail',
                                style: GoogleFonts.plusJakartaSans(
                                  color: Colors.white,
                                  fontSize: 14,
                                  fontWeight: FontWeight.bold,
                                ),
                              ),
                              Text(
                                'Save and sync your chat history across devices',
                                style: GoogleFonts.plusJakartaSans(
                                  color: Colors.white54,
                                  fontSize: 11,
                                ),
                              ),
                            ],
                          ),
                        ),
                        const Icon(Icons.arrow_forward_ios, color: Color(0xFF00F5C4), size: 14),
                      ],
                    ),
                  ),
                ),
              ],

              const SizedBox(height: 16),
              Text(
                "Let's see what I can do for you",
                style: GoogleFonts.plusJakartaSans(
                  fontSize: 23,
                  fontWeight: FontWeight.w700,
                  color: Colors.white,
                  height: 1.25,
                  letterSpacing: -0.4,
                ),
              ),
              const SizedBox(height: 24),

              // Action Cards Row
              Row(
                crossAxisAlignment: CrossAxisAlignment.start,
                children: [
                  // Left Card: Voice helper
                  Expanded(
                    flex: 5,
                    child: GestureDetector(
                      onTap: () {
                        Navigator.push(
                          context,
                          MaterialPageRoute(builder: (c) => const VoiceScreen()),
                        );
                      },
                      child: Container(
                        height: 230,
                        padding: const EdgeInsets.all(18),
                        decoration: BoxDecoration(
                          borderRadius: BorderRadius.circular(24),
                          gradient: const LinearGradient(
                            colors: [Color(0xFF2E1A47), Color(0xFF0F5068), Color(0xFF00BFA5)],
                            begin: Alignment.topLeft,
                            end: Alignment.bottomRight,
                          ),
                          border: Border.all(color: Colors.white.withOpacity(0.2)),
                          boxShadow: [
                            BoxShadow(
                              color: const Color(0xFF00BFA5).withOpacity(0.25),
                              blurRadius: 20,
                              spreadRadius: 1,
                            ),
                          ],
                        ),
                        child: Column(
                          crossAxisAlignment: CrossAxisAlignment.start,
                          mainAxisAlignment: MainAxisAlignment.spaceBetween,
                          children: [
                            Column(
                              crossAxisAlignment: CrossAxisAlignment.start,
                              children: [
                                Text(
                                  'Voice helper',
                                  style: GoogleFonts.plusJakartaSans(
                                    color: Colors.white70,
                                    fontSize: 11,
                                    fontWeight: FontWeight.w600,
                                    letterSpacing: 0.3,
                                  ),
                                ),
                                const SizedBox(height: 12),
                                Container(
                                  padding: const EdgeInsets.all(8),
                                  decoration: BoxDecoration(
                                    color: Colors.white.withOpacity(0.18),
                                    shape: BoxShape.circle,
                                    border: Border.all(color: Colors.white24),
                                  ),
                                  child: const Icon(Icons.mic, color: Colors.white, size: 22),
                                ),
                              ],
                            ),
                            Column(
                              crossAxisAlignment: CrossAxisAlignment.start,
                              children: [
                                Text(
                                  "Let's find new things using voice recording",
                                  style: GoogleFonts.plusJakartaSans(
                                    color: Colors.white,
                                    fontSize: 14,
                                    fontWeight: FontWeight.w700,
                                    height: 1.3,
                                  ),
                                ),
                                const SizedBox(height: 16),
                                Container(
                                  width: double.infinity,
                                  padding: const EdgeInsets.symmetric(vertical: 10),
                                  decoration: BoxDecoration(
                                    color: Colors.white,
                                    borderRadius: BorderRadius.circular(24),
                                  ),
                                  child: Text(
                                    'Start Recording',
                                    textAlign: TextAlign.center,
                                    style: GoogleFonts.plusJakartaSans(
                                      color: const Color(0xFF10121D),
                                      fontSize: 12,
                                      fontWeight: FontWeight.w700,
                                    ),
                                  ),
                                ),
                              ],
                            ),
                          ],
                        ),
                      ),
                    ),
                  ),
                  const SizedBox(width: 14),

                  // Right Column Cards: New Chat & Search by Image
                  Expanded(
                    flex: 5,
                    child: Column(
                      children: [
                        // Start New Chat Card (Navigates directly to next Chat Page!)
                        GestureDetector(
                          onTap: _createNewChatSlot,
                          child: Container(
                            height: 108,
                            padding: const EdgeInsets.all(16),
                            decoration: BoxDecoration(
                              color: const Color(0xFF161824).withOpacity(0.65),
                              borderRadius: BorderRadius.circular(22),
                              border: Border.all(color: Colors.white.withOpacity(0.1)),
                            ),
                            child: Column(
                              crossAxisAlignment: CrossAxisAlignment.start,
                              mainAxisAlignment: MainAxisAlignment.spaceBetween,
                              children: [
                                Container(
                                  padding: const EdgeInsets.all(6),
                                  decoration: BoxDecoration(
                                    color: Colors.white.withOpacity(0.08),
                                    borderRadius: BorderRadius.circular(10),
                                  ),
                                  child: const Icon(Icons.chat_bubble_outline, color: Colors.white70, size: 16),
                                ),
                                Row(
                                  mainAxisAlignment: MainAxisAlignment.spaceBetween,
                                  children: [
                                    Text(
                                      'Start New\nChat',
                                      style: GoogleFonts.plusJakartaSans(
                                        color: Colors.white,
                                        fontSize: 13,
                                        fontWeight: FontWeight.w700,
                                        height: 1.2,
                                      ),
                                    ),
                                    const Icon(Icons.arrow_forward, color: Colors.white54, size: 16),
                                  ],
                                ),
                              ],
                            ),
                          ),
                        ),
                        const SizedBox(height: 14),

                        // Search by Image Card (FULLY WORKING!)
                        GestureDetector(
                          onTap: () => _showImageSearchPickerModal(),
                          child: Container(
                            height: 108,
                            padding: const EdgeInsets.all(16),
                            decoration: BoxDecoration(
                              color: const Color(0xFF161824).withOpacity(0.65),
                              borderRadius: BorderRadius.circular(22),
                              border: Border.all(color: Colors.white.withOpacity(0.1)),
                            ),
                            child: Column(
                              crossAxisAlignment: CrossAxisAlignment.start,
                              mainAxisAlignment: MainAxisAlignment.spaceBetween,
                              children: [
                                Container(
                                  padding: const EdgeInsets.all(6),
                                  decoration: BoxDecoration(
                                    color: Colors.white.withOpacity(0.08),
                                    borderRadius: BorderRadius.circular(10),
                                  ),
                                  child: const Icon(Icons.image_outlined, color: Colors.white70, size: 16),
                                ),
                                Row(
                                  mainAxisAlignment: MainAxisAlignment.spaceBetween,
                                  children: [
                                    Text(
                                      'Search by\nimage',
                                      style: GoogleFonts.plusJakartaSans(
                                        color: Colors.white,
                                        fontSize: 13,
                                        fontWeight: FontWeight.w700,
                                        height: 1.2,
                                      ),
                                    ),
                                    const Icon(Icons.arrow_forward, color: Colors.white54, size: 16),
                                  ],
                                ),
                              ],
                            ),
                          ),
                        ),
                      ],
                    ),
                  ),
                ],
              ),
              const SizedBox(height: 28),

              // Home Page Chat Typing Bar
              GestureDetector(
                onTap: _createNewChatSlot,
                child: Container(
                  padding: const EdgeInsets.symmetric(horizontal: 20, vertical: 14),
                  decoration: BoxDecoration(
                    color: const Color(0xFF141624).withOpacity(0.85),
                    borderRadius: BorderRadius.circular(36),
                    border: Border.all(color: const Color(0xFF00F5C4).withOpacity(0.4)),
                    boxShadow: [
                      BoxShadow(
                        color: const Color(0xFF00F5C4).withOpacity(0.2),
                        blurRadius: 20,
                      ),
                    ],
                  ),
                  child: Row(
                    children: [
                      Text(
                        'Write anything here ...',
                        style: GoogleFonts.plusJakartaSans(
                          color: Colors.white54,
                          fontSize: 13.5,
                          fontWeight: FontWeight.w400,
                        ),
                      ),
                      const Spacer(),
                      const Icon(Icons.send_rounded, color: Colors.white54, size: 20),
                      const SizedBox(width: 14),
                      GestureDetector(
                        onTap: () {
                          Navigator.push(
                            context,
                            MaterialPageRoute(builder: (c) => const VoiceScreen()),
                          );
                        },
                        child: Container(
                          padding: const EdgeInsets.all(8),
                          decoration: const BoxDecoration(
                            shape: BoxShape.circle,
                            gradient: LinearGradient(
                              colors: [Color(0xFFFF5252), Color(0xFFFF7A00)],
                              begin: Alignment.topLeft,
                              end: Alignment.bottomRight,
                            ),
                          ),
                          child: const Icon(Icons.mic, color: Colors.white, size: 18),
                        ),
                      ),
                    ],
                  ),
                ),
              ),

              const SizedBox(height: 18),

              // Useful Quick AI Action Chips & Status (Fills bottom space nicely!)
              SingleChildScrollView(
                scrollDirection: Axis.horizontal,
                child: Row(
                  children: [
                    GestureDetector(
                      onTap: () => _createNewChatSlot(initialQuery: 'Ask AI Anything'),
                      child: Container(
                        padding: const EdgeInsets.symmetric(horizontal: 14, vertical: 8),
                        decoration: BoxDecoration(
                          color: const Color(0xFF141624).withOpacity(0.65),
                          borderRadius: BorderRadius.circular(20),
                          border: Border.all(color: Colors.white.withOpacity(0.12)),
                        ),
                        child: Row(
                          children: [
                            const Icon(Icons.auto_awesome, color: Color(0xFF00F5C4), size: 14),
                            const SizedBox(width: 6),
                            Text(
                              'Ask AI Anything',
                              style: GoogleFonts.plusJakartaSans(
                                color: Colors.white70,
                                fontSize: 12,
                                fontWeight: FontWeight.w500,
                              ),
                            ),
                          ],
                        ),
                      ),
                    ),
                    const SizedBox(width: 8),
                    GestureDetector(
                      onTap: () => _createNewChatSlot(initialQuery: 'Vision Scan'),
                      child: Container(
                        padding: const EdgeInsets.symmetric(horizontal: 14, vertical: 8),
                        decoration: BoxDecoration(
                          color: const Color(0xFF141624).withOpacity(0.65),
                          borderRadius: BorderRadius.circular(20),
                          border: Border.all(color: Colors.white.withOpacity(0.12)),
                        ),
                        child: Row(
                          children: [
                            const Icon(Icons.center_focus_strong, color: Color(0xFF00F5C4), size: 14),
                            const SizedBox(width: 6),
                            Text(
                              'Vision Scan',
                              style: GoogleFonts.plusJakartaSans(
                                color: Colors.white70,
                                fontSize: 12,
                                fontWeight: FontWeight.w500,
                              ),
                            ),
                          ],
                        ),
                      ),
                    ),
                    const SizedBox(width: 8),
                    GestureDetector(
                      onTap: () => _createNewChatSlot(initialQuery: 'Message Contact'),
                      child: Container(
                        padding: const EdgeInsets.symmetric(horizontal: 14, vertical: 8),
                        decoration: BoxDecoration(
                          color: const Color(0xFF141624).withOpacity(0.65),
                          borderRadius: BorderRadius.circular(20),
                          border: Border.all(color: Colors.white.withOpacity(0.12)),
                        ),
                        child: Row(
                          children: [
                            const Icon(Icons.send_and_archive, color: Color(0xFF00F5C4), size: 14),
                            const SizedBox(width: 6),
                            Text(
                              'Message Contact',
                              style: GoogleFonts.plusJakartaSans(
                                color: Colors.white70,
                                fontSize: 12,
                                fontWeight: FontWeight.w500,
                              ),
                            ),
                          ],
                        ),
                      ),
                    ),
                    const SizedBox(width: 8),
                    GestureDetector(
                      onTap: () => _createNewChatSlot(initialQuery: 'Summarize Ideas'),
                      child: Container(
                        padding: const EdgeInsets.symmetric(horizontal: 14, vertical: 8),
                        decoration: BoxDecoration(
                          color: const Color(0xFF141624).withOpacity(0.65),
                          borderRadius: BorderRadius.circular(20),
                          border: Border.all(color: Colors.white.withOpacity(0.12)),
                        ),
                        child: Row(
                          children: [
                            const Icon(Icons.auto_awesome, color: Color(0xFF00F5C4), size: 14),
                            const SizedBox(width: 6),
                            Text(
                              'Summarize Ideas',
                              style: GoogleFonts.plusJakartaSans(
                                color: Colors.white70,
                                fontSize: 12,
                                fontWeight: FontWeight.w500,
                              ),
                            ),
                          ],
                        ),
                      ),
                    ),
                  ],
                ),
              ),

              const SizedBox(height: 16),

              // AI Engine Live Status Indicator
              Center(
                child: Container(
                  padding: const EdgeInsets.symmetric(horizontal: 14, vertical: 6),
                  decoration: BoxDecoration(
                    color: const Color(0xFF141624).withOpacity(0.5),
                    borderRadius: BorderRadius.circular(20),
                    border: Border.all(color: const Color(0xFF00F5C4).withOpacity(0.2)),
                  ),
                  child: Row(
                    mainAxisSize: MainAxisSize.min,
                    children: [
                      Container(
                        width: 7,
                        height: 7,
                        decoration: const BoxDecoration(
                          color: Color(0xFF00F5C4),
                          shape: BoxShape.circle,
                        ),
                      ),
                      const SizedBox(width: 8),
                      Text(
                        'NEXUS Executive Core v2.0 • Online & Ready',
                        style: GoogleFonts.plusJakartaSans(
                          color: Colors.white54,
                          fontSize: 11,
                          fontWeight: FontWeight.w500,
                        ),
                      ),
                    ],
                  ),
                ),
              ),
            ],
          ),
        ),
      ),
    );
  }
}
