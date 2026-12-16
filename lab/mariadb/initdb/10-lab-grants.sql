-- Lets the lab's diagnosis checks read the processlist, InnoDB transactions and the slow log
-- as the WordPress user, the way a host's support account would.
GRANT PROCESS ON *.* TO 'wordpress'@'%';
GRANT SELECT ON mysql.slow_log TO 'wordpress'@'%';
