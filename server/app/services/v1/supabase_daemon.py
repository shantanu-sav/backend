"""
Simple Supabase Project Creation Daemon

Continuously monitors the pool and creates projects when needed.
Runs as a background process on Fly.io.
"""
import sys
import os
import time
import httpx
import signal
import logging
import threading
from datetime import datetime
from http.server import HTTPServer, BaseHTTPRequestHandler

# Add server directory to path
# sys.path.insert(0, os.path.join(os.path.dirname(__file__), '..', '..'))
sys.path.insert(0, os.path.join(os.path.dirname(__file__), '..', '..', '..'))


from app.models.database import SessionLocal
from app.services.v1.supabase_db_service import SupabaseDBService
from app.services.v1.supabase_project_pool_service import SupabaseProjectPoolService
from app.core.constants import SUPABASE_BASE_NAME
from app.core.config import settings

# Configure logging - unbuffered for immediate output
handler = logging.StreamHandler(sys.stdout)
handler.setLevel(logging.DEBUG)
handler.setFormatter(logging.Formatter('%(asctime)s - [DAEMON] - %(levelname)s - %(message)s'))
handler.flush = lambda: sys.stdout.flush()

# Remove all existing handlers
for h in logging.root.handlers[:]:
    logging.root.removeHandler(h)

# Configure root logger
logging.root.setLevel(logging.DEBUG)
logging.root.addHandler(handler)

# Get module logger
logger = logging.getLogger(__name__)
logger.setLevel(logging.DEBUG)

# Ensure Python stdout is unbuffered
os.environ['PYTHONUNBUFFERED'] = '1'


class HealthCheckHandler(BaseHTTPRequestHandler):
    """Simple HTTP handler for health checks"""
    
    # Reference to daemon instance
    daemon = None
    
    def do_GET(self):
        """Handle GET requests"""
        if self.path == '/healthz' or self.path == '/health':
            # Health check endpoint
            self.send_response(200)
            self.send_header('Content-type', 'application/json')
            self.end_headers()
            ip = httpx.get("https://api.ipify.org").text
            instance_id = os.getenv("FLY_MACHINE_ID", "unknown")

            
            status = {
                "status": "healthy",
                "service": "supabase-daemon",
                "running": self.daemon.running if self.daemon else False,
                "timestamp": datetime.now().isoformat(),
                "ip": ip, 
                "instance_id": instance_id
            }
            
            import json
            self.wfile.write(json.dumps(status).encode())
        else:
            # 404 for other paths
            self.send_response(404)
            self.end_headers()
    
    def log_message(self, format, *args):
        """Suppress default logging"""
        pass


class SupabaseDaemon:
    """Simple daemon that maintains Supabase project pool"""
    
    def __init__(
        self,
        check_interval: int = 300,  # Check every 5 minutes
        min_unallocated: int = 10,   # Minimum unallocated projects to maintain
        batch_size: int = 3,         # Create 3 projects at a time
        health_port: int = 8080      # Health check port
    ):
        self.check_interval = check_interval
        self.min_unallocated = min_unallocated
        self.batch_size = batch_size
        self.health_port = health_port
        self.running = True
        
        # Initialize services
        self.supabase_service = SupabaseDBService()
        self.pool_service = SupabaseProjectPoolService(self.supabase_service)
        
        # Setup graceful shutdown
        signal.signal(signal.SIGTERM, self.handle_shutdown)
        signal.signal(signal.SIGINT, self.handle_shutdown)
        
        # Start health check server
        self.start_health_server()
        
        logger.info("🚀 Supabase Daemon initialized")
        logger.info(f"   Check interval: {check_interval}s")
        logger.info(f"   Min unallocated: {min_unallocated}")
        logger.info(f"   Batch size: {batch_size}")
        logger.info(f"   Health endpoint: http://0.0.0.0:{health_port}/healthz")
    
    def start_health_server(self):
        """Start HTTP health check server in background thread"""
        HealthCheckHandler.daemon = self  # Pass reference to daemon
        
        def run_server():
            try:
                server = HTTPServer(('0.0.0.0', self.health_port), HealthCheckHandler)
                logger.info(f"🏥 Health check server started on port {self.health_port}")
                server.serve_forever()
            except Exception as e:
                logger.error(f"❌ Health server error: {e}")
        
        health_thread = threading.Thread(target=run_server, daemon=True)
        health_thread.start()
    
    def handle_shutdown(self, signum, frame):
        """Handle graceful shutdown"""
        logger.info(f"Received signal {signum}, shutting down...")
        self.running = False
        # Exit immediately on second Ctrl+C
        if hasattr(self, '_shutdown_count'):
            logger.warning("Force shutdown!")
            sys.exit(0)
        self._shutdown_count = 1
    
    def check_and_replenish_pool(self):
        """Check pool status and create projects if needed"""
        logger.info("🔍 Checking pool status...")
        db = SessionLocal()
        
        try:
            # Get current pool status
            status = self.pool_service.get_pool_status(db)
            
            logger.info("📊 Pool Status:")
            logger.info(f"   Total: {status['total_projects']}")
            logger.info(f"   Allocated: {status['allocated_projects']}")
            logger.info(f"   Unallocated: {status['unallocated_projects']}")
            logger.info(f"   Allocation Rate: {status['allocation_rate']:.1f}%")
            
            # Check if we need to create more projects
            unallocated = status['unallocated_projects']
            
            if unallocated < self.min_unallocated:
                needed = self.min_unallocated - unallocated
                to_create = min(needed, self.batch_size)
                
                logger.info(f"⚠️  Low unallocated projects ({unallocated} < {self.min_unallocated})")
                logger.info(f"🏗️  Creating {to_create} new projects...")
                
                # Create projects
                result = self.pool_service.bulk_create_and_add_to_pool(
                    db=db,
                    count=to_create,
                    base_name=SUPABASE_BASE_NAME,
                    region="us-east-1"
                )
                
                logger.info(f"✅ Created {result['successful']}/{to_create} projects")
                
                if result['failed'] > 0:
                    logger.error(f"❌ Failed to create {result['failed']} projects")
                    for error in result['errors']:
                        logger.error(f"   Error: {error}")
            else:
                logger.info(f"✅ Pool is healthy ({unallocated} unallocated projects) {self.min_unallocated}")
            
        except Exception as e:
            logger.error(f"❌ Error checking pool: {str(e)}")
            import traceback
            logger.error(traceback.format_exc())
        
        finally:
            db.close()
    
    def run(self):
        """Main daemon loop"""
        logger.info("🎬 Daemon started")
        
        iteration = 0
        
        while self.running:
            try:
                iteration += 1
                logger.info(f"\n{'='*60}")
                logger.info(f"Iteration #{iteration} - {datetime.now().strftime('%Y-%m-%d %H:%M:%S')}")
                logger.info(f"{'='*60}")
                
                # Check and replenish pool
                self.check_and_replenish_pool()
                
                # Sleep until next check
                if self.running:
                    logger.info(f"💤 Sleeping for {self.check_interval}s...\n")
                    # Use interruptible sleep - wake up every second to check if we should exit
                    for _ in range(self.check_interval):
                        if not self.running:
                            break
                        time.sleep(1)
                
            except Exception as e:
                logger.error(f"❌ Error in main loop: {str(e)}")
                time.sleep(60)  # Wait 1 minute before retrying
        
        logger.info("🛑 Daemon stopped")


def main():
    """Entry point"""
    logger.info("🚀 Starting Supabase Daemon...")
    
    # Configuration from environment variables
    check_interval = int(os.getenv('CHECK_INTERVAL', '30'))  # 30 seconds default for testing
    min_unallocated = settings.supabase_pool_size
    batch_size = int(os.getenv('BATCH_SIZE', '3'))
    health_port = int(os.getenv('HEALTH_PORT', '8080'))
    
    logger.info("Configuration:")
    logger.info(f"  Check interval: {check_interval}s")
    logger.info(f"  Min unallocated: {min_unallocated}")
    logger.info(f"  Batch size: {batch_size}")
    logger.info(f"  Health port: {health_port}")
    
    # Create and run daemon
    daemon = SupabaseDaemon(
        check_interval=check_interval,
        min_unallocated=min_unallocated,
        batch_size=batch_size,
        health_port=health_port
    )
    
    daemon.run()


if __name__ == "__main__":
    main()